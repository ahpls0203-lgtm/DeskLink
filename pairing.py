"""仅在用户主动绑定时加载联网和二维码依赖。"""
import base64, io, time, urllib.parse
import requests
from PIL import Image
from xiaomi_cloud import QrCodeXiaomiCloudClient
from binding import Notice, show

class XiaomiHTTPS(requests.Session):
    """只访问小米登录和米家服务，禁用环境中的额外认证配置。"""
    def __init__(self):
        super().__init__()
        self.trust_env=False
    def send(self, request, **opts):
        dest=urllib.parse.urlsplit(request.url)
        host=dest.hostname or ""
        if dest.scheme!="https" or not host.endswith((".xiaomi.com",".mi.com",".xiaomi.net",".mi.net",".mi-img.com")) or dest.port not in (None,443):
            raise Notice("登录流程出现未批准的地址，已停止。")
        if request.method=="POST" and (host!="api.io.mi.com" or dest.path not in ("/app/v2/homeroom/gethome","/app/v2/home/home_device_list")):
            raise Notice("超出设备列表查询范围，已停止。")
        if not opts.get("timeout"):
            opts["timeout"]=(6,15)
        opts["verify"]=True
        return super().send(request,**opts)

def login():
    client=QrCodeXiaomiCloudClient("cn")
    client._session=XiaomiHTTPS()
    phase="生成小米登录二维码"
    try:
        resp=client.start_qr_login()
        art=resp.get("qr_image")
        if not art or not art.startswith("data:image/"):
            raise Notice("小米登录页未提供有效二维码，请重试。")
        blob=art.split(",",1)[1]
        with Image.open(io.BytesIO(base64.b64decode(blob))) as im:
            if not 128<=im.width<=2048 or im.width!=im.height or im.convert("L").getextrema()[1]-im.convert("L").getextrema()[0]<100:
                raise Notice("二维码图像异常，请重新获取。")
        show("扫码",blob)
        del resp, art, blob
        expires=time.monotonic()+min(300,int(client._timeout))
        while not client._poll_done:
            if time.monotonic()>expires:
                raise Notice("二维码已过期，请点“重新获取二维码”。")
            time.sleep(.35)
        if client._poll_error:
            raise Notice("扫码等待已结束。如未确认，请重新获取二维码。")
        phase="确认小米登录"
        show("核对授权","正在确认扫码结果。")
        client.complete_qr_login()
        phase="核对充电器"
        show("查找酷态科","正在从米家设备列表中匹配 AD1204U。")
        selected={d.mac:d for d in client.get_devices() if d.model=="njcuk.fitting.ad1204" and d.mac}
        if len(selected)>1:
            raise Notice("米家中有多台同款设备，请先确认目标。未连接。")
        if not selected:
            raise Notice("未找到绑定的国行 AD1204U，请核对米家账号、型号和地区。")
        return next(iter(selected.values()))
    except Notice: raise
    except Exception as exc:
        raise Notice(phase+"未完成（"+type(exc).__name__+"）。") from None
    finally:
        client._session.close()
