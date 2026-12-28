import Foundation
import AppKit
import Security
import ServiceManagement
import Darwin

// 每台充电器仅保留本机蓝牙配对材料。钥匙串项目不参与云同步。
enum LocalBinding {
    static let query:[String:Any]=[kSecClass as String:kSecClassGenericPassword,
        kSecAttrService as String:"org.desklink.menubar.charger",
        kSecAttrAccount as String:"AD1204U"]
    static func read()->(OSStatus,Data?) {
        var q=query
        q[kSecMatchLimit as String]=kSecMatchLimitOne
        q[kSecReturnData as String]=true
        var result:CFTypeRef?
        let rc=SecItemCopyMatching(q as CFDictionary,&result)
        return (rc,result as? Data)
    }
    static func put(_ data:Data)->Bool {
        var q=query
        q[kSecValueData as String]=data
        q[kSecAttrLabel as String]="DeskLink · 酷态科蓝牙配对"
        var rc=SecItemAdd(q as CFDictionary,nil)
        if rc==errSecDuplicateItem {
            rc=SecItemUpdate(query as CFDictionary,[kSecValueData as String:data] as CFDictionary)
        }
        guard rc==errSecSuccess else{return false}
        let (check,value)=read()
        return check==errSecSuccess && value==data
    }
}
let support=FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/DeskLink")
let fm=FileManager.default
final class App:NSObject,NSApplicationDelegate,NSMenuDelegate,NSWindowDelegate {
    let item=NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
    let menu=NSMenu()
    var worker:Process?
    var pin:Pipe?
    let dashboard = NSMenuItem()
    var menuGeneration = 0
    var summary = Snapshot()
    var displayed: Readout?
    let management = NSMenu()
    let loginItem = NSMenuItem(title:"登录时自动启动",action:#selector(toggleLogin),keyEquivalent:"")
    let bindingItem = NSMenuItem()
    var auth="尚未检查"
    var phase="启动中"
    var exitRequested=false
    var win:NSWindow?
    var title:NSTextField!
    var note:NSTextField!
    var picture:NSImageView!
    var retry:NSButton!
    var lock:Int32 = -1
    var generation=0
    var pairing=false
    var lastState:Date=Date()
    var stopAt:Date?
    var registrationStarted=false
    var retryKey=false
    var nextKey=Date()
    func save(_ name:String,_ msg:String) {
        try? msg.write(to:support.appendingPathComponent(name),atomically:true,encoding:.utf8)
    }
    func marker(_ name:String)->Bool{fm.fileExists(atPath:support.appendingPathComponent(name).path)}
    func applicationDidFinishLaunching(_ notification:Notification) {
        umask(0o077)
        lock=open(support.appendingPathComponent("app.lock").path,O_CREAT|O_RDWR,0o600)
        guard lock>=0 && flock(lock,LOCK_EX|LOCK_NB)==0 else {exit(0)}
        signal(SIGPIPE,SIG_IGN)
        configureMenu()
        refreshDisplay()
        let refresh = Timer(timeInterval: 3, repeats: true) { [weak self] _ in self?.refreshDisplay() }
        RunLoop.main.add(refresh, forMode: .common)
        RunLoop.main.add(refresh, forMode: .eventTracking)
        let setup=CommandLine.arguments.contains("--setup")
        if setup {window()}
        start(setup)
        Timer.scheduledTimer(withTimeInterval:4,repeats:true){[weak self] _ in self?.tick()}
        tick()
    }
    func tick(){
        if exitRequested{return}
        if marker("unregister") {
            try? fm.removeItem(at:support.appendingPathComponent("unregister"))
            if SMAppService.mainApp.status == .enabled {
                do {try SMAppService.mainApp.unregister()} catch {save("login-error","取消登录项失败")}
            }
        }
        if retryKey && !pairing && Date()>=nextKey {
            nextKey=Date().addingTimeInterval(60)
            let (rc,key)=LocalBinding.read()
            if rc==errSecSuccess,let value=key,let line=String(data:value,encoding:.utf8){
                command(line)
                auth="已读取"
                retryKey=false
            }
        }
        if !marker("register") {registrationStarted=false}
        if marker("register") && !registrationStarted {
            registrationStarted=true
            try? fm.removeItem(at:support.appendingPathComponent("register"))
            if SMAppService.mainApp.status != .enabled {
                do {try SMAppService.mainApp.register()} catch {save("login-error","登录项启用失败")}
            }
        }
        let login=SMAppService.mainApp.status
        let msg="登录项 "+(login == .enabled ? "已启用":login == .requiresApproval ? "等待允许":"未启用")+"\n钥匙串 "+auth+"\n"+phase
        if (try? String(contentsOf:support.appendingPathComponent("app-state.txt"),encoding:.utf8)) != msg {save("app-state.txt",msg)}
        if let p=worker,p.isRunning && !pairing && Date().timeIntervalSince(lastState)>150 {
            if let at=stopAt {
                if Date().timeIntervalSince(at)>30 {p.terminate()}
            }else{command("quit");stopAt=Date()}
        }
    }
    func configureMenu() {
        menu.delegate = self
        menu.addItem(dashboard)
        menu.addItem(.separator())
        let manage = menu.addItem(withTitle: "管理", action: nil, keyEquivalent: "")
        manage.submenu = management
        management.addItem(bindingItem)
        management.addItem(withTitle: "重新绑定酷态科…", action: #selector(pair), keyEquivalent: "").target = self
        management.addItem(.separator())
        loginItem.target = self
        management.addItem(loginItem)
        menu.addItem(withTitle: "退出 DeskLink", action: #selector(quit), keyEquivalent: "").target = self
        item.button?.imagePosition = .imageOnly
        item.button?.title = ""
        item.menu = menu
    }
    func menuNeedsUpdate(_ menu: NSMenu) {
        // 面板在 AppKit 询问菜单内容时才创建，首次展开也要立即画出当前帧。
        menuGeneration += 1
        if dashboard.view == nil { dashboard.view = StatusPanel() }
        bindingItem.title = "本机配对 · " + auth
        let status = SMAppService.mainApp.status
        loginItem.state = status == .enabled ? .on : .off
        loginItem.title = status == .requiresApproval ? "允许登录时启动…" : "登录时自动启动"
        refreshDisplay()
    }
    func menuDidClose(_ menu: NSMenu) {
        let closed = menuGeneration
        DispatchQueue.main.async { [weak self] in
            guard let self, self.menuGeneration == closed else { return }
            self.dashboard.view = nil
        }
    }
    func refreshDisplay() {
        let value = Readout(summary)
        (dashboard.view as? StatusPanel)?.render(value)
        if value == displayed { return }
        if displayed?.fan != value.fan || displayed?.battery != value.battery {
            item.button?.image = statusImage(value.fan, value.battery)
        }
        item.button?.setAccessibilityLabel(value.accessibility)
        item.button?.toolTip = "DeskLink"
        displayed = value
    }
    @objc func toggleLogin(){
        do {
            if SMAppService.mainApp.status == .enabled {try SMAppService.mainApp.unregister()}
            else if SMAppService.mainApp.status == .requiresApproval {SMAppService.openSystemSettingsLoginItems()}
            else {try SMAppService.mainApp.register()}
        }catch{SMAppService.openSystemSettingsLoginItems()}
        tick()
    }
    @objc func quit(){NSApp.terminate(nil)}
    func applicationShouldTerminate(_ sender:NSApplication)->NSApplication.TerminateReply {
        exitRequested=true
        guard let p=worker,p.isRunning else{return .terminateNow}
        command("quit")
        DispatchQueue.main.asyncAfter(deadline:.now()+22){
            if p.isRunning {p.terminate();NSApp.reply(toApplicationShouldTerminate:true)}
        }
        return .terminateLater
    }
    func applicationWillTerminate(_ notification:Notification){save("app-state.txt","已停止")}
    func windowWillClose(_ notification:Notification) {
        if let w=notification.object as? NSWindow,w===win { NSApp.setActivationPolicy(.accessory) }
    }
    func reveal() {
        guard let w=win else{return}
        NSApp.setActivationPolicy(.regular)
        w.level = .modalPanel
        w.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        if let rect=NSScreen.screens.first?.visibleFrame {
            w.setFrameTopLeftPoint(NSPoint(x:rect.minX+56,y:rect.maxY-56))
        }
        if w.isMiniaturized {w.deminiaturize(nil)}
        NSApp.unhide(nil)
        w.makeKeyAndOrderFront(nil)
        w.orderFrontRegardless()
        NSApp.activate(ignoringOtherApps:true)
    }
    func window(){
        if win==nil{
            let w=NSWindow(contentRect:NSRect(x:0,y:0,width:480,height:552),styleMask:[.closable,.titled,.miniaturizable],backing:.buffered,defer:false)
            w.title="DeskLink · 酷态科授权"
            w.isReleasedWhenClosed=false
            w.isRestorable=false
            w.delegate=self
            w.center()
            func label(_ rect:NSRect,_ size:CGFloat)->NSTextField{
                let f=NSTextField(wrappingLabelWithString:"")
                f.frame=rect
                f.font = .systemFont(ofSize:size,weight:size>16 ? .semibold:.regular)
                f.alignment = .center
                w.contentView?.addSubview(f)
                return f
            }
            title=label(NSRect(x:15,y:490,width:450,height:39),21)
            picture=NSImageView(frame:NSRect(x:60,y:123,width:360,height:360))
            picture.imageScaling = .scaleProportionallyUpOrDown
            picture.wantsLayer=true
            picture.layer?.backgroundColor=NSColor.white.cgColor
            w.contentView?.addSubview(picture)
            note=label(NSRect(x:22,y:36,width:436,height:79),13)
            retry=NSButton(title:"重新获取二维码",target:self,action:#selector(pair))
            retry.frame=NSRect(x:160,y:8,width:160,height:32)
            w.contentView?.addSubview(retry)
            win=w
        }
        reveal()
        update("正在准备米家授权","请使用绑定酷态科 10 号 Ultra 的米家账号。")
    }
    func update(_ h:String,_ text:String){
        phase=h
        guard win != nil else{return}
        title.stringValue=h
        note.stringValue=text
        picture.image=nil
        picture.isHidden=true
        retry.isHidden=true
    }
    @objc func pair(){
        guard auth != "等待系统确认" else {return}
        if pairing{reveal();return}
        window()
        pairing=true
        command("pair")
    }
    func command(_ line:String){try? pin?.fileHandleForWriting.write(contentsOf:Data((line+"\n").utf8))}
    func receive(_ k:String,_ v:String){
        lastState=Date()
        if k=="状态" {
            summary = (try? JSONDecoder().decode(Snapshot.self, from: Data(v.utf8))) ?? Snapshot()
            refreshDisplay()
            if !pairing{phase="后台监测中"}
            return
        }
        if k=="绑定" {
            let data=Data(v.utf8)
            let ok=LocalBinding.put(data)
            retryKey=false
            auth=ok ? "已保存并复核":"保存失败"
            pairing=false
            update(ok ? "酷态科已绑定":"钥匙串保存失败",ok ? "已校验蓝牙连接。今后可从菜单栏风扇图标查看运行状态。":"请检查本机登录钥匙串。")
            if ok {DispatchQueue.main.asyncAfter(deadline:.now()+2){if !self.pairing{self.win?.orderOut(nil);NSApp.setActivationPolicy(.accessory)}}}
            tick()
            return
        }
        if k=="扫码" {
            update("请用米家 App 扫码","扫码确认后，将从米家设备列表中匹配这台充电器。\n仅把酷态科蓝牙连接信息存入此 Mac 的登录钥匙串。\n不保存米家密码、账号会话或二维码。")
            if let d=Data(base64Encoded:v),let im=NSImage(data:d){
                picture.image=im
                picture.isHidden=false
                reveal()
                win?.displayIfNeeded()
                phase="二维码已显示"
            }
        }else if k=="接管" {
            update("正在连接酷态科","请退出手机上的充电器详情页。若 Mac 提示蓝牙权限，请允许。")
        }else if k=="绑定失败"{
            pairing=false
            update("未能完成绑定",v)
            retry.isHidden=false
        }else if ["核对授权","查找酷态科"].contains(k){update(k,v)}
        tick()
    }
    func start(_ setup:Bool){
        generation+=1
        let g=generation
        stopAt=nil
        var payload:[String:Any]=["setup":setup]
        auth="等待系统确认"
        retryKey=false
        // 显式设置仍先核对原绑定，普通启动沿用温控独立运行的路径。
        if setup {
            let (rc,token)=LocalBinding.read()
            if rc==errSecSuccess,let secret=token,let bind=try? JSONSerialization.jsonObject(with:secret) as? [String:String] {
                payload["binding"]=bind
                auth="已读取"
            }else{auth=rc==errSecItemNotFound ? "未绑定":"暂时不可读"}
            retryKey=rc != errSecSuccess && rc != errSecItemNotFound
            nextKey=Date().addingTimeInterval(60)
        }
        pairing=setup
        let p=Process(),input=Pipe(),out=Pipe()
        pin=input
        worker=p
        let base=Bundle.main.resourceURL!
        p.executableURL=base.appendingPathComponent("runtime/bin/python3.12")
        p.arguments=["-I","-B","-S","-u",base.appendingPathComponent("service.py").path]
        p.currentDirectoryURL=support
        p.environment=["HOME":fm.homeDirectoryForCurrentUser.path,"PATH":"/usr/bin:/bin:/usr/sbin:/sbin","LANG":"en_US.UTF-8","TMPDIR":NSTemporaryDirectory()]
        p.standardInput=input
        p.standardOutput=out
        p.standardError=FileHandle.nullDevice
        lastState=Date()
        do{try p.run()}catch{phase="后台启动失败";return}
        if var data=try? JSONSerialization.data(withJSONObject:payload){
            data.append(10)
            try? input.fileHandleForWriting.write(contentsOf:data)
        }
        // 系统授权等待与硬盘温控分离。仍然只通过私有管道把已授权的绑定交给当前后台。
        if !setup {
            DispatchQueue.global(qos:.userInitiated).async {
                let (rc,key)=LocalBinding.read()
                DispatchQueue.main.async {
                    guard self.generation==g, p.isRunning, !self.pairing, !self.exitRequested else {return}
                    if rc==errSecSuccess,let value=key,let line=String(data:value,encoding:.utf8) {
                        self.command(line)
                        self.auth="已读取"
                    } else {
                        self.auth=rc==errSecItemNotFound ? "未绑定":"暂时不可读"
                        self.retryKey=rc != errSecItemNotFound && rc != errSecUserCanceled && rc != errSecAuthFailed
                        self.nextKey=Date().addingTimeInterval(60)
                    }
                    self.tick()
                }
            }
        }
        DispatchQueue.global().async {
            var buf=Data()
            while true {
                let ended = autoreleasepool { () -> Bool in
                    let packet=out.fileHandleForReading.availableData
                    if packet.isEmpty { return true }
                    buf.append(packet)
                    while let i=buf.firstIndex(of:10){
                        let row=Data(buf[..<i])
                        buf.removeSubrange(...i)
                        if let vals=try? JSONDecoder().decode([String].self,from:row),vals.count==2{
                            DispatchQueue.main.async{if self.generation==g{self.receive(vals[0],vals[1])}}
                        }
                    }
                    return false
                }
                if ended { break }
            }
            p.waitUntilExit()
            DispatchQueue.main.async{
                if self.exitRequested{NSApp.reply(toApplicationShouldTerminate:true);return}
                self.summary = Snapshot()
                self.refreshDisplay()
                self.phase="后台进程已退出，准备重连"
                self.tick()
                DispatchQueue.main.asyncAfter(deadline:.now()+12){if !self.exitRequested{self.start(false)}}
            }
        }
    }
}
@main
struct DeskLink {
    static func main() {
        let app = NSApplication.shared
        let agent = App()
        app.setActivationPolicy(CommandLine.arguments.contains("--setup") ? .regular : .accessory)
        app.delegate = agent
        withExtendedLifetime(agent) { app.run() }
    }
}
