"""Fixed Store ABI for descriptor-owned Rust storage. No path-based write entrypoint."""
import ctypes
import errno
import os
import native_runtime

_loaded=None

def enabled():
    return native_runtime.STORAGE_LIBRARY is not None

def _library():
    global _loaded
    path=native_runtime.STORAGE_LIBRARY
    if not path or not os.path.isabs(path):
        raise OSError(errno.ENOSYS,"Нативное хранилище недоступно.")
    if _loaded is None or _loaded[0]!=path:
        # Never choose a different library or source implementation on failure.
        try:
            lib=ctypes.CDLL(path)
            lib.mosaic_storage_open_directory_v1.argtypes=[ctypes.c_char_p,ctypes.c_size_t]
            lib.mosaic_storage_read_regular_v1.argtypes=[ctypes.c_int,ctypes.c_void_p,ctypes.c_size_t,ctypes.c_uint64]
            lib.mosaic_storage_hash_copy_v1.argtypes=[ctypes.c_int,ctypes.c_int,ctypes.c_uint64,ctypes.c_void_p]
            lib.mosaic_storage_stage_manifest_v1.argtypes=[ctypes.c_int,ctypes.c_int,ctypes.c_char_p,ctypes.c_size_t]
            for name in ("open_directory","read_regular","hash_copy","stage_manifest"):
                getattr(lib,"mosaic_storage_"+name+"_v1").restype=ctypes.c_int64
        except (OSError,AttributeError) as exc:
            # Missing/incorrect ABI is never the same as an optional input
            # being absent in the user's project.
            raise OSError(errno.ENOSYS,"Нативное хранилище недоступно.") from exc
        _loaded=(path,lib)
    return _loaded[1]

def _result(value):
    if value<0:
        no=-value
        raise OSError(no,os.strerror(no))
    return value

def open_directory(path):
    raw=os.fsencode(path)
    return _result(_library().mosaic_storage_open_directory_v1(raw,len(raw)))

def read_regular(fd,size,limit):
    if size<0 or size>limit:
        raise ValueError("Неверный размер входного файла")
    # The descriptor's original size bounds allocation. One spare byte
    # distinguishes actual EOF from a concurrent growth of the file.
    out=ctypes.create_string_buffer(size+1)
    n=_result(_library().mosaic_storage_read_regular_v1(fd,out,size+1,limit))
    if n>size:
        raise OSError("Нативное хранилище вернуло неполный результат.")
    return out.raw[:n]

def hash_copy(source,sink,limit):
    digest=ctypes.create_string_buffer(32)
    count=_result(_library().mosaic_storage_hash_copy_v1(source,sink if sink is not None else -1,limit,digest))
    if count>limit:
        raise OSError("Нативное хранилище превысило размер снимка.")
    return count,digest.raw.hex()

def stage_manifest(source,sink,content):
    if not isinstance(content,bytes):
        raise ValueError("Для подготовки нужен исходный набор байтов.")
    if _result(_library().mosaic_storage_stage_manifest_v1(source,sink,content,len(content)))!=0:
        raise OSError(errno.EIO,"Нативное хранилище не подтвердило подготовку.")
