"""离线校验打包结果的规则、故障处理与设备命令。禁止真实蓝牙和登录。"""
import sys,asyncio,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
r=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(r))
import service as svc
from hardware import Charger,Cooler,FRAMES
from policy import Battery,Thermal,validate_c2,allowed
import sensors
class PolicyTests(unittest.TestCase):
    def test_debounce(self):
        for value,started,goal in [(30,False,True),(60,True,False),(80,True,False),(0,False,True),(100,True,False)]:
            rule=Battery()
            for s in (0,9,18):self.assertIsNone(rule.sample(s,value,started))
            self.assertIs(rule.sample(21,value,started),goal)
            self.assertIsNone(rule.sample(32,value,goal))
    def test_charge_range(self):
        # 由授权的边界直接计算期望，避免测试和实现共用阈值。
        for level in range(101):
            for enabled in (False,True):
                goal=True if level<=30 else False if level>=60 else None
                change=None if goal==enabled else goal
                rule=Battery()
                self.assertIsNone(rule.sample(0,level,enabled))
                self.assertIsNone(rule.sample(10,level,enabled))
                self.assertIs(rule.sample(20,level,enabled),change)
                self.assertIs(allowed(level,not enabled),change is not None)
    def test_stop_interrupted(self):
        for sample,online in [(59,True),(None,True),(60,False),(101,True),(True,True)]:
            rule=Battery()
            for t in (0,10):self.assertIsNone(rule.sample(t,60,True))
            self.assertIsNone(rule.sample(20,sample,True,online))
            for t in (30,40):self.assertIsNone(rule.sample(t,60,True))
            self.assertIs(rule.sample(50,60,True),False)
        rule=Battery()
        for t in (0,10,33,43):self.assertIsNone(rule.sample(t,60,True))
        self.assertIs(rule.sample(53,60,True),False)
    def test_break(self):
        for val in [None,31,True,-1,101,'10',55]:
            rule=Battery()
            for t,x in enumerate([30,30,val,30,30]):self.assertIsNone(rule.sample(t*10,x,False))
            self.assertIs(rule.sample(50,30,False),True)
        rule=Battery()
        for t in [0,10,33,44]:self.assertIsNone(rule.sample(t,29,False))
    def test_thermal(self):
        rule=Thermal()
        for t in range(0,120,10):self.assertFalse(rule.sample(t,51))
        self.assertTrue(rule.sample(120,51))
        for t in [46,48,50,55]:self.assertTrue(rule.sample(175,t))
        self.assertFalse(rule.sample(180,45))
        for v in (50,None,False,1000,float('nan')):
            rule=Thermal()
            for t in range(0,220,10):self.assertFalse(rule.sample(t,v if t==110 else 51))
        rule=Thermal()
        for t in [0,10,20,30,40,50,80,90,100,110,120,130,140]:self.assertFalse(rule.sample(t,55))
        self.assertFalse(Thermal(True).sample(1,None))
    def test_switch(self):
        for mask in range(256):
            for new in range(256):
                try:validate_c2(2,16,new,mask)
                except PermissionError:self.assertNotEqual(mask^2,new)
                else:self.assertEqual(mask^2,new)
        for pid in [1,2,3,4,9,10,11,12,17]:
            with self.assertRaises(PermissionError):validate_c2(2,pid,13,15)
    def test_mic_identity(self):
        for name,ok in [('DJI Mic Mini (1)',True),('DJI Mic Mini (2)',False)]:
            bt=json.dumps({'SPBluetoothDataType':[{'device_connected':[{'DJI Mic Mini (1)':{'device_address':'TEST'}}]}]}).encode()
            power=(' -'+name+' (id=1234)\t5%; discharging present: true').encode()
            with patch.object(sensors,'command',side_effect=[bt,power]):
                self.assertEqual(sensors.level(sensors.digest('TEST')),5 if ok else None)

    def test_malformed_status(self):
        with tempfile.TemporaryDirectory() as p,patch.object(svc,'HOME',Path(p)):
            svc.save(svc.HOME/'devices.json',dict(mic='m',disk='d',cooler='c'))
            for damaged in ('[]','{','null','{"time":"never"}','{"time":-1}'):
                for name in ['switch.json','cooling.json']:(svc.HOME/name).write_text(damaged)
                ctrl=svc.Service({})
                self.assertFalse(ctrl.thermal.on)
                self.assertGreater(svc.cooldown(ctrl.last_change),290)

    def test_sensor(self):
        d=sensors.Drive('mock','expected')
        with patch.object(sensors,'drives',return_value=['disk6','disk11']),patch.object(sensors,'smart',side_effect=[('wrong',65),('expected',42)]):
            self.assertEqual(d.read(),42)
        with patch.object(sensors,'drives',return_value=['disk11']),patch.object(sensors,'smart',return_value=('wrong',65)):
            self.assertIsNone(d.read())
    def test_reassert(self):
        for on in [True,False]:
            with tempfile.TemporaryDirectory() as t,patch.object(svc,'HOME',Path(t)):
                svc.save(svc.HOME/'devices.json',dict(mic='m',disk='d',cooler='c'))
                a=svc.Service({})
                a.last_send=100
                a.cool.sent=on
                a.reasserted=False
                self.assertFalse(a.repeat(on,None,109))
                self.assertTrue(a.repeat(on,None,110))
                a.reasserted=True
                a.last_send=110
                self.assertFalse(a.repeat(on,None,229))
                self.assertTrue(a.repeat(on,None,230))
                self.assertFalse(a.repeat(on,True,230))
                a.misses=2
                self.assertTrue(a.repeat(on,False,231))
    def test_cooler(self):
        self.assertEqual(FRAMES[False],('05050000fb','05020000fb'))
        self.assertEqual(FRAMES[True],('0502000058','0505000058'))
    def test_pause(self):
        with tempfile.TemporaryDirectory() as p,patch.object(svc,'HOME',Path(p)),patch.object(svc,'ACTIVE',Path(p)/'active'):
            svc.save(svc.HOME/'devices.json',dict(mic='m',disk='d',cooler='c'))
            a=svc.Service({})
            self.assertFalse(a.permitted())
            a.track_switch(15,13,80)
            b=svc.Service({})
            self.assertGreater(svc.cooldown(b.last_change),290)
class Dummy:
    set_c2=Charger.set_c2
    def __init__(self,m):
        self.m=m
        self.sent=[]
        self.timer=0
    async def read(self,p):
        return {2:[5.1 if self.m&2 else 0,0,0,0],10:self.timer,16:self.m}[p]
    async def send_miot_command(self,s,p,v):
        validate_c2(s,p,v,self.write_mask)
        self.m=v
        self.sent.append(v)
class Integration(unittest.IsolatedAsyncioTestCase):
    async def test_c2(self):
        for m in range(16):
            on=not(m&2)
            t=Dummy(m)
            async def change():return await t.set_c2(m,on,'d',lambda:True,lambda *a:None)
            with patch.object(sensors,'level',return_value=50):
                with self.assertRaises(svc.Notice):await change()
            with patch.object(sensors,'level',return_value=31 if on else 59):
                with self.assertRaises(svc.Notice):await change()
            self.assertFalse(t.sent)
            with patch.object(sensors,'level',return_value=30 if on else 60):
                t.timer=3
                with self.assertRaises(svc.Notice):await change()
                t.timer=0
                async def skip(*a):pass
                with patch('hardware.sleep',skip):await change()
            self.assertEqual(t.sent,[m^2])
            self.assertIsNone(t.write_mask)
    async def test_half_sent(self):
        async def skip(*a):pass
        class Failure:
            def __init__(self,bad=True):
                self.calls=[]
                self.is_connected=True
                self.bad=bad
            async def write_gatt_char(self,uuid,frame,response):
                self.calls.append(frame.hex())
                if self.bad and len(self.calls)==2:raise IOError()
        with patch('hardware.sleep',skip):
            for enabled in (False,True):
                cooler=Cooler('mock')
                c=cooler.client=Failure()
                with self.assertRaises(IOError):await cooler.apply(enabled,lambda:True)
                self.assertEqual(c.calls[-2:],list(FRAMES[False]))
                self.assertIsNone(cooler.sent)
            cooler=Cooler('mock')
            c=cooler.client=Failure(False)
            with self.assertRaises(svc.Notice):await cooler.apply(True,lambda:not c.calls)
            self.assertEqual(c.calls,['0502000058','05050000fb','05020000fb'])
            cooler=Cooler('mock')
            c=cooler.client=Failure(False)
            async def failprobe():raise TimeoutError()
            cooler.probe=failprobe
            with self.assertRaises(TimeoutError):await cooler.apply(True,lambda:True)
            self.assertEqual(c.calls[-2:],list(FRAMES[False]))
            c.is_connected=False
            await cooler.compensate()
            self.assertTrue(cooler.needs_off)
            c=cooler.client=Failure(False)
            cooler.probe=skip
            await cooler.apply(True,lambda:True)
            self.assertEqual(c.calls,list(FRAMES[False]+FRAMES[True]))
            self.assertFalse(cooler.needs_off)

if __name__=='__main__':unittest.main(argv=[sys.argv[0]],verbosity=2)
