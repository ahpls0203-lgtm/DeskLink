"""只读取已选设备。盘号可变，每次校验设备身份和温度。"""
from pathlib import Path
import subprocess as sp, json, re, hashlib, plistlib

MODEL='WD_BLACK SN850X 1000GB'
def digest(text):
    return hashlib.sha256(text.strip().lower().encode()).hexdigest()
def command(args,timeout=6):
    return sp.check_output(args,timeout=timeout,stderr=sp.DEVNULL)

def microphone():
    data=json.loads(command(['/usr/sbin/system_profiler','SPBluetoothDataType','-json']))['SPBluetoothDataType']
    rows=[(name,v.get('device_address')) for g in data for z in g.get('device_connected',[]) for name,v in z.items() if 'DJI Mic Mini' in name]
    if len(rows)==1 and rows[0][1]:return rows[0][0],digest(rows[0][1])
    return None,None

def mic_id():
    return microphone()[1]

def level(expected):
    try:
        name,identity=microphone()
        if not expected or not name or identity!=expected:return None
        lines=[x for x in command(['/usr/bin/pmset','-g','accps'],3).decode().splitlines() if 'DJI Mic Mini' in x]
        if len(lines)!=1 or not re.search(r'present:\s*true\b',lines[0]):return None
        match=re.match(r'^\s*-?'+re.escape(name)+r'(?:\s+\(id=\d+\))?\s+(\d{1,3})%\s*;',lines[0])
        if match and 0<=int(match[1])<=100:return int(match[1])
    except Exception:pass
    return None

def drives():
    candidates=plistlib.loads(command(['/usr/sbin/diskutil','list','-plist','external','physical']))['WholeDisks']
    media=plistlib.loads(command(['/usr/sbin/ioreg','-r','-c','IOMedia','-l','-d','1','-a']))
    return [entry['BSD Name'] for entry in media if entry.get('Whole') and entry.get('IORegistryEntryName')==MODEL+' Media' and entry.get('BSD Name') in candidates]

def smart(prog,disk):
    if not re.fullmatch(r'disk[0-9]+',disk):return None
    raw=sp.run([str(prog),'-i','-A','-j','-d','nvme','/dev/'+disk],capture_output=True,timeout=6)
    if raw.returncode<0 or raw.returncode&7:return None
    d=json.loads(raw.stdout)
    if d.get('model_name')!=MODEL or not d.get('serial_number'):return None
    temp=d.get('temperature',{}).get('current')
    if type(temp)!=int or not 0<=temp<=125:return None
    return digest(d['serial_number']),temp

class Drive:
    def __init__(self,prog,expected):
        self.prog=prog
        self.expected=expected
        self.last=None

    def read(self):
        try:
            devs=drives()
            if self.last in devs:devs=[self.last]+[v for v in devs if v!=self.last]
            for disk in devs:
                try:r=smart(self.prog,disk)
                except Exception:continue
                if r and r[0]==self.expected:
                    self.last=disk
                    return r[1]
        except Exception:pass
        self.last=None
        return None
