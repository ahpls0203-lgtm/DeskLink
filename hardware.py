"""蓝牙设备适配层。充电器只允许读指定字段和切换 C2。"""
import asyncio, contextlib, time
from binding import BleakScanner,CuktechBLEController,mac_str_to_bytes,UUID_FE95,decode_port,Notice
from policy import validate_c2,target_mask,allowed
from bleak import BleakClient
from asyncio import wait_for,sleep
import sensors

class Charger(CuktechBLEController):
    write_mask=None
    async def send_miot_command(self,siid,piid,value=None):
        validate_c2(siid,piid,value,self.write_mask)
        return await super().send_miot_command(siid,piid,value)
    def _build_miot_tlv(self,seq,siid,piid,value=None):
        validate_c2(siid,piid,value,self.write_mask)
        return super()._build_miot_tlv(seq,siid,piid,value)

    @classmethod
    async def open_device(cls,record):
        target=mac_str_to_bytes(record['mac'])
        if len(target)!=6:raise Notice('设备不匹配')
        found=await BleakScanner.find_device_by_filter(lambda _,adv:(adv.service_data or {}).get(UUID_FE95,b'')[-6:]==target,timeout=12)
        if not found:raise Notice('等待酷态科蓝牙')
        c=cls(record['mac'],bytes.fromhex(record['token']))
        c.mac=found.address
        try:
            await wait_for(c.connect(),22)
            await sleep(2)
            await wait_for(c.read_device_info(),16)
            if not await wait_for(c.authenticate(),45):raise Notice('蓝牙授权校验未通过')
            await c.read(16)
            return c
        except BaseException:
            await c.close()
            raise

    async def close(self):
        with contextlib.suppress(Exception):await wait_for(self.disconnect(),5)
        if self.client and self.client.is_connected:
            with contextlib.suppress(Exception):await wait_for(self.client.disconnect(),5)

    async def read(self,pid):
        r=await wait_for(self.send_miot_command(2,pid),12)
        if not r or r.get('piid')!=pid or r.get('value') is None:raise Notice('读取酷态科失败')
        raw=r['raw']
        if len(raw)<14 or raw[6]!=2 or raw[7]!=pid:raise Notice('属性回读不符')
        if 1<=pid<=4 and len(raw)==17:
            v=decode_port(pid,raw)
            return [v['voltage'],v['current'],v['power'],v['status_raw']]
        if pid in (10,16):
            n=raw[11]
            if n in (1,2,4) and len(raw)>=13+n:
                value=int.from_bytes(raw[13:13+n],'little')
                if pid!=16 or 0<=value<256:return value
        raise Notice('回读格式异常')

    async def set_c2(self,old,on,mic,guard,attempt):
        if target_mask(old,on)==old:return
        if await self.read(10)!=0:raise Notice('C2 已有定时，暂停切换')
        if await self.read(16)!=old:raise Notice('端口状态有变化')
        b=await asyncio.to_thread(sensors.level,mic)
        if not allowed(b,on):raise Notice('麦克风读数已变化')
        if await self.read(16)!=old or not guard():raise Notice('重新核对端口')
        target=target_mask(old,on)
        validate_c2(2,16,target,old)
        attempt(old,target,b)
        self.write_mask=old
        try:await wait_for(self.send_miot_command(2,16,target),14)
        finally:self.write_mask=None
        for _ in range(6):
            await sleep(.55)
            m=await self.read(16)
            if m&~2!=old&~2:raise Notice('其他开关状态发生变化')
            c=await self.read(2)
            if m==target and (4.7<=c[0]<=5.6 if on else c[0]==0 and c[1]==0):return c
        raise Notice('C2 输出未能确认')

# 沿用现场验证过的两组帧。关闭时先停半导体，开启时先启风扇。
WRITE='0000A001-0000-1000-8000-00805F9B34FB'
NOTIFY='0000A002-0000-1000-8000-00805F9B34FB'
FRAMES={True:('0502000058','0505000058'),False:('05050000fb','05020000fb')}
POLL=bytes.fromhex('0506000000')
class Cooler:
    def __init__(self,address):
        self.address=address
        self.client=None
        self.sent=None
        self.queue=asyncio.Queue()
        self.telemetry=None
        self.last_poll=0
        self.needs_off=False
        self.sent_at=0
    def receive(self,sender,d):
        if len(d)>=8 and d[1:3]==b'\x06\x00':
            self.queue.put_nowait([int.from_bytes(d[i:i+1],'little',signed=True) for i in (5,7)])

    async def close(self):
        self.sent=None
        c,self.client=self.client,None
        if c and c.is_connected:
            with contextlib.suppress(Exception):await wait_for(c.disconnect(),5)
    async def connect(self):
        if self.client and self.client.is_connected:return
        await self.close()
        dev=await BleakScanner.find_device_by_address(self.address,timeout=7)
        if not dev or dev.address.lower()!=self.address.lower():raise Notice('寻找黑鲨')
        self.client=BleakClient(dev,timeout=10)
        await wait_for(self.client.connect(),12)
        await wait_for(self.client.start_notify(NOTIFY,self.receive),5)
    async def probe(self):
        while not self.queue.empty():self.queue.get_nowait()
        await wait_for(self.client.write_gatt_char(WRITE,POLL,response=False),3)
        self.telemetry=await wait_for(self.queue.get(),3)
        self.last_poll=time.monotonic()
    async def compensate(self):
        # 不能原子写两帧。任一失败时立即尽力关闭两项，断联则下次连接先补关。
        self.sent=None
        self.needs_off=True
        for _ in range(2):
            if not self.client or not self.client.is_connected:return
            ok=True
            for frame in FRAMES[False]:
                try:
                    await wait_for(self.client.write_gatt_char(WRITE,bytes.fromhex(frame),response=False),1.7)
                    await sleep(.14)
                except Exception:ok=False
            if ok:
                self.needs_off=False
                return

    async def apply(self,on,guard,force=False):
        await self.connect()
        if self.needs_off:
            await self.compensate()
            if self.needs_off:raise Notice('等候重连补关')
        if not guard():raise Notice('已暂停或样本已失效')
        changed=self.sent!=on or force
        try:
            if changed:
                self.sent=None
                self.needs_off=True
                for frame in FRAMES[on]:
                    if on and not guard():raise Notice('控制已暂停')
                    await wait_for(self.client.write_gatt_char(WRITE,bytes.fromhex(frame),response=False),3)
                    await sleep(.14)
            if changed or time.monotonic()-self.last_poll>=30:await self.probe()
        except BaseException:
            await self.compensate()
            raise
        # 遥测仅能证明蓝牙响应，开度没有单独读回，保留“已发送”语义。
        self.sent=on
        self.needs_off=False
        if changed:self.sent_at=time.time()
        return changed
