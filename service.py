"""登录联动进程。通过私有管道与菜单栏应用交换数据，状态文件只写运行读数。"""
import sys,os
from pathlib import Path
BASE=Path(__file__).resolve().parent
sys.path[:0]=[str(BASE),str(BASE/'deps')]
os.umask(0o077)
import asyncio,contextlib,time,json,signal,datetime,subprocess,fcntl,threading,math
from asyncio import sleep
import sensors
from policy import Battery,Thermal
from hardware import Cooler,Charger
from binding import login,Notice,show
HOME=Path.home()/'Library/Application Support/DeskLink'
ACTIVE=HOME/'active'

def load(path,default):
    try:
        loaded=json.loads(path.read_text())
        return loaded if type(loaded)==dict else default
    except Exception:return default
def save(path,obj):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(obj,ensure_ascii=False)+'\n')
    temp.replace(path)
def log(event,**values):
    path=HOME/'events.jsonl'
    if path.exists() and path.stat().st_size>1024*1024:path.replace(HOME/'previous.jsonl')
    with path.open('a') as f:
        f.write(json.dumps(dict(time=datetime.datetime.now().isoformat(timespec='seconds'),event=event,**values),ensure_ascii=False)+'\n')
def legacy():
    try:return subprocess.run(['/usr/bin/pgrep','-x','coolerdaemon'],capture_output=True,timeout=3).returncode!=1
    except Exception:return True
def reason(e):
    return str(e) if type(e)==Notice else type(e).__name__
def cooldown(stamp):
    return max(0,300-max(0,time.time()-stamp)) if type(stamp) in (int,float) and stamp else 0

class Service:
    def __init__(self,options):
        self.cfg=load(HOME/'devices.json',{})
        self.drive=sensors.Drive(BASE/'smartctl',self.cfg['disk'])
        self.cool=Cooler(self.cfg['cooler'])
        latch=load(HOME/'cooling.json',{})
        self.thermal=Thermal(latch.get('enabled') is True and latch.get('disk')==self.cfg['disk'])
        self.battery=Battery()
        self.misses=0
        self.last_frame=0
        self.record=options.get('binding')
        self.key_wait=not self.record and not options.get('setup')
        file=HOME/'switch.json'
        stamp=load(file,{}).get('time')
        self.last_change=0
        if file.exists():
            if type(stamp) in (int,float) and math.isfinite(stamp) and 0<stamp<=time.time():
                self.last_change=stamp
            else:
                # 损坏或时钟倒退时从当前时刻重新执行冷却，不跳过防误触。
                self.last_change=time.time()
                save(file,dict(time=self.last_change))
                log('已重新设置开关冷却时间')
        self.change_after=time.monotonic()+cooldown(self.last_change)
        self.pair=asyncio.Event()
        if options.get('setup'):self.pair.set()
        self.end=asyncio.Event()
        self.s=dict(disk=None,cooling='等待读盘',mic=None,charger='等待授权',c2=None)
        self.last_log={}
        self.c=None
        self.control=False
        self.pending=None
    def report(self,part,**fields):
        self.s.update(fields)
        self.s[part+'_at']=int(time.time())
        self.s['active']=ACTIVE.exists()
        save(HOME/'status.json',self.s)
        comparison=(fields.get('cooling'),fields.get('charger'),fields.get('mic'),fields.get('c2'),self.s['active'])
        if self.last_log.get(part)!=comparison:
            log(part,**fields)
            self.last_log[part]=comparison
        show('状态',json.dumps(self.s,ensure_ascii=False))
    def permitted(self):
        return ACTIVE.is_file() and not self.end.is_set()
    def track_switch(self,old,new,b):
        self.last_change=time.time()
        self.change_after=time.monotonic()+300
        self.pending=bool(new&2)
        save(HOME/'switch.json',dict(time=self.last_change))
        log('C2 指令',old=old,new=new,battery=b)
    async def connect(self,record):
        self.c=await Charger.open_device(record)
        self.battery.clear()
        log('充电器已认证')
    async def close_charger(self):
        self.battery.clear()
        if self.c:await self.c.close()
        self.c=None
    async def pairing(self):
        self.pair.clear()
        try:
            device=await asyncio.to_thread(login)
            new=dict(mac=device.mac,token=device.token)
            if self.record and self.record['mac'].lower()!=new['mac'].lower():raise Notice('设备已改变，停止绑定')
            await self.close_charger()
            show('接管','正在切换上次临时连接')
            await sleep(3)
            await self.connect(new)
            self.record=new
            self.key_wait=False
            show('绑定',json.dumps(new))
        except Exception as e:
            await self.close_charger()
            show('绑定失败',reason(e))
            log('绑定失败',reason=reason(e))
    async def read_charge(self):
        if not self.c or not self.c.client or not self.c.client.is_connected:
            await self.close_charger()
            await self.connect(self.record)
        p={str(i):await self.c.read(i) for i in (2,4,1,3)}
        m=await self.c.read(16)
        enabled=bool(m&2)
        level=await asyncio.to_thread(sensors.level,self.cfg['mic'])
        state='已连接'
        if level is None:state='麦克风离线或电量未知'
        if not self.permitted():self.battery.clear()
        if self.pending is not None:
            ok=enabled==self.pending and (4.7<=p['2'][0]<=5.6 if enabled else p['2'][0]==0)
            if ok:
                log('C2 延后核实',enabled=enabled,port=p['2'])
                self.pending=None
            else:state='C2 输出待核对'
        stamp=time.monotonic()
        if not 0<time.time()-self.last_frame<=22:self.battery.clear()
        self.last_frame=time.time()
        apply=self.battery.sample(stamp,level,enabled,self.permitted())
        self.report('power',mic=level,charger=state,c2=enabled,ports=p,mask=m)
        if apply is not None and time.monotonic()>=self.change_after:
            self.battery.clear()
            if await self.c.read(10)!=0:
                self.report('power',charger='C2 已有定时，暂缓切换')
                return
            port=await self.c.set_c2(m,apply,self.cfg['mic'],self.permitted,self.track_switch)
            if port is not None:
                self.pending=None
                log('C2 已核实',enabled=apply,battery=level,port=port)
                p['2']=port
                self.report('power',mic=level,charger='已连接',c2=apply,ports=p,mask=m^2)
    async def charger_loop(self):
        count=0
        while not self.end.is_set():
            wait=10
            try:
                if self.pair.is_set():await self.pairing()
                if self.record:
                    await self.read_charge()
                    count=0
                else:
                    self.report('power',mic=await asyncio.to_thread(sensors.level,self.cfg['mic']),charger='尚未绑定酷态科',c2=None,ports={})
            except Exception as e:
                count+=1
                self.report('power',charger='等待重连 · '+reason(e),mic=None,c2=None,ports={},mask=None)
                await self.close_charger()
                wait=min(60,5*2**min(4,count-1))
            with contextlib.suppress(asyncio.TimeoutError):await asyncio.wait_for(self.pair.wait(),wait)
    def evidence(self,on):
        # 只用独立计量的 USB-A 功率发现掉档，绝不写 USB-A 或合并口。
        p=self.s.get('ports',{})
        a=p.get('4')
        sample=self.s.get('power_at',0)
        if not a or not 0<=time.time()-sample<=25 or sample<self.cool.sent_at+3:return None
        if a[3]==17 or p['3'][0]!=0 or a[0]<4 or a[3]!=1:return None
        return 4.0<=a[2]<=8.5 if on else a[2]<=1.0

    def repeat(self,on,match,stamp):
        # 温度反馈不是档位确认。缺少独立功率时，首次在 10 秒后补发，再每 120 秒重申。
        if self.cool.sent!=on:
            self.reasserted=False
            return False
        age=stamp-self.last_send
        if match is True:
            self.reasserted=False
            return False
        if match is None:
            return age>=(120 if self.reasserted else 10)
        return self.misses>=2 and age>=(60 if self.reasserted else 15)

    async def cooling_loop(self):
        last_sample=last_power=0
        self.last_send=0
        self.reasserted=False
        while not self.end.is_set():
            started=time.time()
            temp=None
            try:
                temp=await asyncio.to_thread(self.drive.read)
                busy=await asyncio.to_thread(legacy)
                if not self.permitted() or busy:
                    self.thermal.since=None
                    self.report('ssd',disk=temp,cooling='旧屏幕程序仍在运行' if busy else '等待接管',cold=None)
                    if self.cool.client:await self.cool.close()
                else:
                    self.control=True
                    stamp=time.monotonic()
                    if not 0<started-last_sample<=22:self.thermal.since=None
                    last_sample=started
                    on=self.thermal.sample(stamp,temp)
                    match=self.evidence(on)
                    if self.s.get('power_at',0)!=last_power:
                        self.misses=self.misses+1 if match is False else 0
                        last_power=self.s.get('power_at',0)
                    force=self.repeat(on,match,stamp)
                    def guard():return self.permitted() and 0<=time.time()-started<28 and not legacy()
                    attempted=self.cool.sent!=on or force
                    if attempted:
                        self.misses=0
                    changed=await self.cool.apply(on,guard,force)
                    if changed:
                        self.last_send=time.monotonic()
                        self.reasserted=force
                        save(HOME/'cooling.json',dict(enabled=on,disk=self.cfg['disk']))
                        log('黑鲨已发指令并收到遥测',temp=temp,enabled=on,telemetry=self.cool.telemetry)
                    match=self.evidence(on)
                    state='已发双 12%' if on else '已发双关'
                    if match is True:state+=' · 功率相符'
                    elif match is False:state+=' · 功率不符'
                    else:state+=' · 等待功率核对'
                    if temp is None:state='硬盘缺测 · '+state
                    elif self.thermal.since!=None:state='高温计时中 · '+state
                    self.report('ssd',disk=temp,cooling=state,cold=self.cool.telemetry[0],hot=self.cool.telemetry[1],target=on,matched=match,since=self.thermal.since)
            except Exception as e:
                self.thermal.since=None
                self.report('ssd',disk=temp,cooling='等待重试 · '+reason(e),cold=None,hot=None,target=None,matched=None)
                await self.cool.close()
            await sleep(max(1,10-(time.time()-started)))
    def retry_binding(self,line):
        if not self.key_wait or self.record or self.pair.is_set():return
        with contextlib.suppress(Exception):
            fresh=json.loads(line)
            if isinstance(fresh,dict) and set(fresh)=={'mac','token'}:
                self.record=fresh
                self.key_wait=False

    async def run(self):
        loop=asyncio.get_running_loop()
        for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,self.end.set)
        def commands():
            for line in sys.stdin:
                if line.strip()=='pair':loop.call_soon_threadsafe(self.pair.set)
                if line.strip()=='quit':break
                if line.startswith('{'):loop.call_soon_threadsafe(self.retry_binding,line)
            loop.call_soon_threadsafe(self.end.set)
        threading.Thread(target=commands,daemon=True).start()
        log('服务启动',bound=bool(self.record),active=ACTIVE.exists())
        jobs=[asyncio.create_task(f()) for f in (self.cooling_loop,self.charger_loop,self.end.wait)]
        await asyncio.wait(jobs,return_when=asyncio.FIRST_COMPLETED)
        self.end.set()
        for j in jobs:j.cancel()
        await asyncio.gather(*jobs,return_exceptions=True)
        if self.control and not legacy():
            with contextlib.suppress(Exception):await asyncio.wait_for(self.cool.apply(False,lambda:True,True),12)
        await asyncio.gather(self.cool.close(),self.close_charger(),return_exceptions=True)
        log('服务退出')
if __name__=='__main__':
    with (HOME/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        asyncio.run(Service(json.loads(sys.stdin.readline())).run())
