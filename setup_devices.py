"""只在安装时运行，绑定已经实测过的硬盘、麦克风和黑鲨。"""
from pathlib import Path
import sensors,json,sys,os,uuid
def configure(folder,address):
    os.umask(0o077)
    dst=folder/'devices.json'
    if dst.exists():raise RuntimeError('已有设备绑定，未覆盖')
    mic=sensors.mic_id()
    if not mic or sensors.level(mic) is None:raise RuntimeError('未确认唯一大疆麦克风')
    choices=[r for v in sensors.drives() if (r:=sensors.smart(Path(__file__).resolve().parent/'.build/build/DeskLink.app/Contents/Resources/smartctl',v))]
    if len(choices)!=1:raise RuntimeError('未确认唯一目标 SSD')
    devices=dict(mic=mic,disk=choices[0][0],cooler=str(uuid.UUID(address)).upper())
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    with dst.open('x') as f:json.dump(devices,f)
    print('已保存设备绑定。默认暂停自动控制。')
if __name__=='__main__':
    if len(sys.argv)!=2:raise SystemExit('请提供此 Mac 上确认过的黑鲨 CoreBluetooth UUID')
    configure(Path.home()/'Library/Application Support/DeskLink',sys.argv[1])
