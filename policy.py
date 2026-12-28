"""两套独立规则，只消费本轮新样本。"""
import math

CHARGE_AT = 30
STOP_AT = 60

class Battery:
    def __init__(self):
        self.clear()

    def clear(self):
        self.direction=None
        self.first=self.last=None
        self.count=0

    def sample(self,now,level,enabled,online=True):
        if type(level)!=int or not 0<=level<=100 or not online or type(enabled)!=bool:
            self.clear()
            return None
        direction=True if level<=CHARGE_AT else False if level>=STOP_AT else None
        if direction is None or direction==enabled:
            self.clear()
            return None
        if self.direction!=direction or self.last is None or not 0<now-self.last<=22:
            self.clear()
            self.direction=direction
            self.first=now
        self.last=now
        self.count+=1
        if self.count>=3 and now-self.first>=20:
            return direction
        return None

class Thermal:
    def __init__(self,previous=False):
        self.on=previous is True
        self.since=self.last=None

    def sample(self,now,temp):
        if self.last is None or not 0<now-self.last<=22:
            self.since=None
        self.last=now
        if type(temp) not in (int,float) or not math.isfinite(temp) or temp<0 or temp>125:
            self.on=False
            self.since=None
        elif temp<=45:
            self.on=False
            self.since=None
        elif temp<=50 or self.on:
            self.since=None
        else:
            if self.since is None:self.since=now
            if now-self.since>=120:
                self.on=True
                self.since=None
        return self.on

def validate_c2(service,pid,value,mask):
    if type(service)!=int or service!=2 or type(pid)!=int:raise PermissionError()
    if value is None and pid in (1,2,3,4,10,16):return
    if pid==16 and type(value)==int and type(mask)==int and 0<=mask<256 and value==mask^2:return
    raise PermissionError()

def target_mask(mask,enable):
    if type(mask)!=int or not 0<=mask<256 or type(enable)!=bool:raise ValueError()
    return mask|2 if enable else mask&~2

def allowed(level,enable):
    return type(level)==int and (0<=level<=CHARGE_AT if enable else STOP_AT<=level<=100)
