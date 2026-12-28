"""在打包时生成校验源码内容的缓存，不启动服务、不读取账户或设备。"""
import importlib.util
import sys
from pathlib import Path

def modules(root):
    sys.path.insert(0, str(root))
    import service, concurrent.futures.thread, encodings.idna, xml.parsers.expat
    from bleak.backends.corebluetooth import client, scanner
    # 这些包装器在初始化后会移除元数据模块，仍需提前编译，避免启动时解析大文件。
    sources = {p for group in ('CoreFoundation', 'Foundation', 'CoreBluetooth', 'dispatch')
               for p in (root / 'deps' / group).glob('*.py')}
    for module in tuple(sys.modules.values()):
        file = getattr(module, '__file__', None)
        if file and file.endswith('.py'):
            path = Path(file).resolve()
            if path.is_relative_to(root):
                sources.add(path)
    if any(x in sys.modules for x in ('requests','PIL.Image','xiaomi_cloud','pairing')):
        raise RuntimeError('普通启动不应加载扫码组件')
    return sources

def main(root):
    sources = modules(root)
    import py_compile
    for path in sorted(sources):
        target = py_compile.compile(str(path), dfile=str(path.relative_to(root)), doraise=True,
                                    invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
        info = Path(target).read_bytes()[:16]
        if (info[:4] != importlib.util.MAGIC_NUMBER or int.from_bytes(info[4:8], 'little') != 3
                or info[8:] != importlib.util.source_hash(path.read_bytes())):
            raise RuntimeError('编译缓存不匹配 ' + path.name)
    print('已预编译并核对启动模块', len(sources))

if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
