"""离线检查签名包的编译缓存和首次授权路径。不访问任何真实设备、凭据或网络。"""
import importlib.util
import sys
from pathlib import Path

def check(root):
    sys.path.insert(0, str(root))
    import service, binding, concurrent.futures.thread
    from bleak.backends.corebluetooth import client, scanner
    for m in ('pairing', 'requests', 'PIL.Image', 'xiaomi_cloud'):
        assert m not in sys.modules, m
    for m in ('CoreBluetooth', 'Foundation', 'CoreFoundation', 'dispatch'):
        assert (root/'deps'/m/'_metadata.py').is_file(), m
        assert Path(importlib.util.cache_from_source(str(root/'deps'/m/'_metadata.py'))).is_file(), m
    files = list(root.rglob('*.pyc'))
    assert files
    for item in files:
        path = Path(importlib.util.source_from_cache(str(item)))
        assert path.resolve().is_relative_to(root) and path.is_file()
        data = item.read_bytes()
        assert data[:4] == importlib.util.MAGIC_NUMBER and data[4:8] == b'\x03\x00\x00\x00'
        assert data[8:16] == importlib.util.source_hash(path.read_bytes())
    print('启动路径无扫码组件，已回读全部带源码校验的缓存',len(files))
    # 用本地生成的黑白色块替代二维码，验证惰性导入、图像校验、流程结束及网络限制。
    import base64, io, types
    from unittest.mock import patch
    from PIL import Image
    import xiaomi_cloud
    qr=Image.new("L",(128,128),color=255)
    qr.putpixel((10,10),0)
    buf=io.BytesIO()
    qr.save(buf,format='PNG')
    image='data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()
    fake=types.SimpleNamespace(model='njcuk.fitting.ad1204',mac='SIMULATED',token='SIMULATED')
    class Offline:
        _timeout=60
        _poll_done=True
        _poll_error=None
        def __init__(self,region): assert region=='cn'
        def start_qr_login(self):return {'qr_image':image}
        def complete_qr_login(self):pass
        def get_devices(self):return [fake]
    with patch.object(xiaomi_cloud,'QrCodeXiaomiCloudClient',Offline),patch.object(binding,'show') as shown:
        assert service.login() is fake
        assert [x.args[0] for x in shown.call_args_list]==['扫码','核对授权','查找酷态科']
        import pairing
        with pairing.XiaomiHTTPS() as session:
            assert session.trust_env is False
            for address,method in [('http://api.io.mi.com','GET'),('https://invalid.example','GET'),
                                   ('https://api.io.mi.com/invalid','POST')]:
                try: session.send(types.SimpleNamespace(url=address,method=method))
                except binding.Notice:continue
                raise AssertionError('登录请求缺少限制')
    print('模拟绑定及请求边界通过')

if __name__=='__main__':
    check(Path(sys.argv[1]).resolve())
