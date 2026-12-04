"""Local file operations for Herdr. JSON in argv; never interprets a shell string."""
import ctypes
import errno
import json
import os
import shutil
import stat
import subprocess
import sys


WINDOWS = sys.platform == 'win32'
# Names Windows reserves for devices, with or without an extension.
RESERVED = {'con', 'prn', 'aux', 'nul', *(f'com{i}' for i in range(1, 10)), *(f'lpt{i}' for i in range(1, 10))}


def path(value):
    if not isinstance(value, str) or not os.path.isabs(value) or '\0' in value:
        raise ValueError('Нужен абсолютный путь')
    return os.path.normpath(value)


def child(parent, name):
    if not isinstance(name, str) or not name.strip() or name in ('.', '..') or '/' in name or '\0' in name:
        raise ValueError('Введите имя без /, . или ..')
    if WINDOWS and (any(c in name for c in '\\:*?"<>|') or any(ord(c) < 32 for c in name)
                    or name.endswith((' ', '.')) or name.split('.')[0].strip().lower() in RESERVED):
        raise ValueError('Windows не разрешает такое имя: без \\ : * ? " < > |, без точки или пробела в конце, не CON, NUL, COM1…')
    return os.path.join(path(parent), name)


def inside(src, dst):
    """True when dst is src itself or lies inside it (never across drives)."""
    try:
        real = os.path.realpath(src)
        return os.path.normcase(os.path.commonpath([real, os.path.realpath(dst)])) == os.path.normcase(real)
    except ValueError:  # different drives on Windows
        return False


def copy_exclusive(src, dst):
    info = os.lstat(src)
    if stat.S_ISLNK(info.st_mode):
        os.symlink(os.readlink(src), dst)
    elif stat.S_ISDIR(info.st_mode):
        if inside(src, dst):
            raise ValueError('Нельзя скопировать папку внутрь неё самой')
        shutil.copytree(src, dst, symlinks=True, copy_function=copy_exclusive)
    elif stat.S_ISREG(info.st_mode):
        with open(src, 'rb') as source, open(dst, 'xb') as target:
            shutil.copyfileobj(source, target)
        shutil.copystat(src, dst, follow_symlinks=False)
    else:
        raise ValueError('Этот тип файла не поддерживается')
    return dst


def move_exclusive(src, dst):
    if src == dst:
        return dst
    if os.path.isdir(src) and not os.path.islink(src):
        # A case-only rename (a.txt -> A.txt) is the same item, not "inside".
        if os.path.normcase(src) != os.path.normcase(dst) and inside(src, dst):
            raise ValueError('Нельзя переместить папку внутрь неё самой')
    if WINDOWS:
        # MoveFileEx without MOVEFILE_REPLACE_EXISTING: an existing name fails,
        # like RENAME_EXCL. A case-only rename of the same item is allowed.
        if os.path.lexists(dst) and os.path.normcase(src) != os.path.normcase(dst):
            raise FileExistsError(errno.EEXIST, 'exists', dst)
        try:
            os.rename(src, dst)
        except OSError as error:
            if getattr(error, 'winerror', None) == 17:  # ERROR_NOT_SAME_DEVICE
                raise ValueError('Между дисками используйте копирование, затем корзину')
            raise
        return dst
    if sys.platform != 'darwin':
        raise ValueError('Перемещение сейчас поддерживается на macOS и Windows')
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renamex_np
    rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(os.fsencode(src), os.fsencode(dst), 4) != 0:  # RENAME_EXCL
        code = ctypes.get_errno()
        if code == errno.EXDEV:
            raise ValueError('Между дисками используйте копирование, затем корзину')
        raise OSError(code, os.strerror(code), dst)
    return dst


def recycle(src):
    """Ask the Windows Shell to recycle the item, with no permanent-delete fallback."""
    from ctypes import wintypes
    from uuid import UUID

    pointer = ctypes.c_void_p
    output = ctypes.POINTER(pointer)

    def guid(value):
        return ctypes.byref((ctypes.c_uint32 * 4).from_buffer_copy(UUID(value).bytes_le))

    def method(obj, slot, result, *argtypes):
        vtable = ctypes.cast(obj, ctypes.POINTER(output))[0]
        return ctypes.WINFUNCTYPE(result, pointer, *argtypes)(vtable[slot])

    def check(result):
        if result < 0:
            raise OSError(None, f'Корзина: не удалось переместить ({result & 0xffffffff:#x})', src, result)

    shell_item_id = guid('43826d1e-e718-42ee-bc55-a1e261c37bfe')  # IID_IShellItem
    transfer_id = guid('00adb003-bde9-45c6-8e29-d09f9353e108')  # IID_ITransferSource
    transfer_handler = guid('d5e346a1-f753-4932-b403-4574800e2498')  # BHID_Transfer
    recycle_folder_id = guid('b7534046-3ecb-4c18-be4e-64cd4cb7d6ac')  # FOLDERID_RecycleBinFolder

    ole32 = ctypes.WinDLL('ole32')
    shell32 = ctypes.WinDLL('shell32')
    parse = shell32.SHCreateItemFromParsingName
    parse.argtypes = [wintypes.LPCWSTR, pointer, pointer, output]
    parse.restype = ctypes.c_long
    known_folder = shell32.SHGetKnownFolderItem
    known_folder.argtypes = [pointer, wintypes.DWORD, pointer, pointer, output]
    known_folder.restype = ctypes.c_long
    ole32.CoInitializeEx.argtypes = [pointer, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.restype = None

    item, parent, bin_item, transfer, recycled = [pointer() for _ in range(5)]
    check(ole32.CoInitializeEx(None, 2))  # COINIT_APARTMENTTHREADED
    try:
        check(parse(src, None, shell_item_id, ctypes.byref(item)))
        get_parent = method(item, 4, ctypes.c_long, output)  # IShellItem::GetParent
        check(get_parent(item, ctypes.byref(parent)))
        check(known_folder(recycle_folder_id, 0, None, shell_item_id, ctypes.byref(bin_item)))
        bind = method(parent, 3, ctypes.c_long, pointer, pointer, pointer, output)  # IShellItem::BindToHandler
        check(bind(parent, None, transfer_handler, transfer_id, ctypes.byref(transfer)))
        recycle_item = method(transfer, 8, ctypes.c_long, pointer, pointer, wintypes.DWORD, output)
        check(recycle_item(transfer, item, bin_item, 0, ctypes.byref(recycled)))  # ITransferSource::RecycleItem
        moved = bool(recycled)
    finally:
        for obj in (recycled, transfer, bin_item, parent, item):
            if obj:
                method(obj, 2, wintypes.ULONG)(obj)  # IUnknown::Release
        ole32.CoUninitialize()
    if not moved or os.path.lexists(src):
        raise ValueError('Не удалось переместить в корзину')


def operate(req):
    action = req['action']
    src = path(req['path'])
    if action == 'directory':
        if not os.path.isdir(src):
            raise ValueError('Папка не найдена')
        return {'path': src}
    if action in ('create-file', 'create-folder'):
        dst = child(src, req['name'])
        if action == 'create-file':
            with open(dst, 'x', encoding='utf-8'):
                pass
        else:
            os.mkdir(dst)
        return {'path': dst}
    if action == 'resolve':
        if not os.path.isdir(src):
            raise ValueError('Папка не найдена')
        return {'path': os.path.realpath(src)}
    if action in ('rename', 'copy', 'move', 'duplicate', 'trash'):
        home = os.path.normcase(os.path.expanduser('~'))
        if src == '/' or os.path.dirname(src) == src or os.path.normcase(src) == home:
            raise ValueError('Выберите файл или вложенную папку')
        os.lstat(src)
    if action == 'rename':
        dst = child(os.path.dirname(src), req['name'])
        return {'path': move_exclusive(src, dst), 'old': src, 'kind': 'move'}
    if action in ('copy', 'move'):
        dst = child(req['destination'], req.get('name') or os.path.basename(src))
        if action == 'copy':
            copy_exclusive(src, dst)
        else:
            move_exclusive(src, dst)
        return {'path': dst, 'old': src, 'kind': action}
    if action == 'duplicate':
        name = os.path.basename(src)
        stem, ext = (name, '') if os.path.isdir(src) else os.path.splitext(name)
        for n in range(1, 10000):
            dst = child(os.path.dirname(src), stem + ' copy' + (f' {n}' if n > 1 else '') + ext)
            if os.path.lexists(dst):
                continue
            copy_exclusive(src, dst)
            return {'path': dst, 'old': src, 'kind': 'copy'}
        raise ValueError('Не удалось подобрать свободное имя')
    if action == 'trash':
        if WINDOWS:
            recycle(src)
            return {'old': src, 'path': None, 'kind': 'trash'}
        if sys.platform != 'darwin':
            raise ValueError('Корзина сейчас поддерживается на macOS и Windows')
        result = subprocess.run(['/usr/bin/trash', '-v', src], capture_output=True, text=True)
        if result.returncode:
            raise ValueError(result.stderr.strip() or f'Корзина: код {result.returncode}')
        prefix = f'# Moved "{src}" to "'
        output = result.stdout.rstrip('\n')
        destination = output[len(prefix):-1] if output.startswith(prefix) and output.endswith('"') else None
        return {'old': src, 'path': destination, 'kind': 'trash'}
    raise ValueError('Неизвестная операция')


if __name__ == '__main__':
    # The answer carries Russian text; Herdr reads it as UTF-8 on every system.
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps(operate(json.loads(sys.argv[1])), ensure_ascii=False))
    except Exception as error:
        message = 'Такое имя уже существует. Исходные файлы сохранены.' if isinstance(error, FileExistsError) else str(error)
        print(json.dumps({'error': message}, ensure_ascii=False))
        sys.exit(1)
