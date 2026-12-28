"""从独立 Python 3.12、虚拟环境和本地依赖构建应用，不启动硬件服务。"""
from pathlib import Path
import shutil,os,subprocess as sp,plistlib,sys
os.umask(0o077)
here=Path(__file__).resolve().parent
work=here/'.build'
app=work/'build'/'DeskLink.app'
mac=app/'Contents/MacOS'
res=app/'Contents/Resources'

def build():
    if app.exists():shutil.rmtree(app)
    res.mkdir(parents=True)
    mac.mkdir()
    vendor=here/'charger'
    assert sp.check_output(['git','-C',str(vendor),'rev-parse','HEAD'],text=True).strip()=='31752b29b2ef0054474748ffce121324f18ad7d4'
    assert not sp.check_output(['git','-C',str(vendor),'status','--porcelain','--','src','state_protocol_v2.py','xiaomi_cloud.py'])
    ignore=shutil.ignore_patterns('__pycache__','*.pyc','.DS_Store')
    for name in ('binding','pairing','hardware','sensors','policy','service'):shutil.copy2(here/(name+'.py'),res)
    shutil.copytree(vendor/'src/cuktech_ble',res/'charger/src/cuktech_ble',ignore=ignore)
    for f in ('xiaomi_cloud.py','state_protocol_v2.py'):shutil.copy2(vendor/f,res/'charger')
    python=(here/'.venv/bin/python').resolve()
    lib=python.parent.parent/'lib/python3.12'
    (res/'runtime/bin').mkdir(parents=True)
    shutil.copy2(python,res/'runtime/bin/python3.12')
    shutil.copytree(lib,res/'runtime/lib/python3.12',ignore=shutil.ignore_patterns('site-packages','*.pyc','__pycache__','.DS_Store'))
    shutil.copytree(here/'.venv/lib/python3.12/site-packages',res/'deps',ignore=ignore)
    smartctl=os.environ.get('SMARTCTL') or shutil.which('smartctl')
    if not smartctl or not os.access(smartctl,os.X_OK):raise SystemExit('请安装 smartmontools 或设置 SMARTCTL 路径')
    shutil.copy2(smartctl,res/'smartctl')
    # 在签名前用包内解释器预编译启动时会用的模块。运行时仍然禁止写缓存。
    sp.run([res/'runtime/bin/python3.12','-I','-S','-B',here/'cache_runtime.py',res],check=True)
    # 仅将用户原图封装为 macOS 应用图标。保留原始 512 像素画面和白底。
    image=here/'assets/DeskLink.png'
    icons=work/'build'/'DeskLink.iconset'
    icons.mkdir(exist_ok=True)
    for points in (16,32,128,256,512):
        for scale in (1,2):
            px=points*scale
            suffix='@2x' if scale==2 else ''
            dst=icons/f'icon_{points}x{points}{suffix}.png'
            if px==512:
                shutil.copyfile(image,dst)
            else:
                sp.run(['/usr/bin/sips','-z',str(px),str(px),image,'--out',dst],stdout=sp.DEVNULL,check=True)
    sp.run(['/usr/bin/iconutil','-c','icns',icons,'-o',res/'DeskLink.icns'],check=True)
    desc='连接酷态科，按大疆电量控制 C2；按指定硬盘的温度调节黑鲨风扇和制冷。'
    info=dict(CFBundleExecutable='DeskLink',CFBundleIdentifier='org.desklink.menubar',CFBundleDisplayName='DeskLink',CFBundleName='DeskLink',CFBundleIconFile='DeskLink.icns',CFBundleVersion='6',CFBundleShortVersionString='1.1.3',CFBundlePackageType='APPL',LSUIElement=True,LSMinimumSystemVersion='13.0',NSBluetoothAlwaysUsageDescription=desc,NSBluetoothPeripheralUsageDescription=desc,NSHighResolutionCapable=True,NSQuitAlwaysKeepsWindows=False)
    (app/'Contents/Info.plist').write_bytes(plistlib.dumps(info))
    sp.run(['/usr/bin/xcrun','swiftc','-O','-module-cache-path',work/'swift-cache',here/'DeskLink.swift',here/'StatusUI.swift','-o',mac/'DeskLink'],check=True)
    sp.run(['codesign','--force','--sign','-',app],check=True)
    sp.run(['codesign','--verify','--strict',app],check=True)
    for test in ('check.py','check_memory.py'):
        sp.run([res/'runtime/bin/python3.12','-I','-B','-S',here/test,res],check=True)
    sp.run(['xcrun','swiftc',here/'StatusUI.swift',here/'check_ui.swift','-o',work/'menu-check'],check=True)
    sp.run([work/'menu-check',work],check=True)
    print('本地构建与离线验证完成',app)
if __name__=='__main__':build()
