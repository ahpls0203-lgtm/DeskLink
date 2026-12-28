import AppKit

// 仅消费进程管道中的最新快照。两路数据各自过期，不能用一方的心跳延长另一方。
struct Snapshot: Decodable {
    var ssd_at, power_at: Double?
    var active, target, matched, c2: Bool?
    var disk, cold, hot, mic, mask: Int?
    var charger, cooling: String?
    var ports: [String: [Double]]?
}

struct Port {
    let volts, amps, watts: Double
    let status: Int
    let enabled: Bool

    init?(_ row: [Double]?, _ mask: Int?, _ index: Int) {
        guard let a = row, a.count == 4, a.allSatisfy({ $0.isFinite && $0 >= 0 }),
              let m = mask, (0...255).contains(m),
              let code = Int(exactly: a[3]), [0, 1, 17].contains(code) else { return nil }
        (volts, amps, watts, status) = (a[0], a[1], a[2], code)
        enabled = m & (1 << (index - 1)) != 0
    }

    var empty: Bool { volts == 0 && amps == 0 && watts == 0 }
    var state: String {
        if !enabled { return empty ? "已断电" : "待核对" }
        if status == 0 { return empty ? "空闲" : "待核对" }
        if volts < 4 { return "待核对" }
        return watts == 0 ? "已供电" : "输出中"
    }
    var power: String { watts == 0 ? "0 W" : String(format: "%.1f W", watts) }
}

enum Fan: Equatable {
    case stopped, running, unknown
    var symbol: String {
        switch self {
        case .stopped: return "fanblades"
        case .running: return "fanblades.fill"
        case .unknown: return "questionmark.circle"
        }
    }
}

struct Readout: Equatable {
    var fan = Fan.unknown
    var battery: Int?
    var disk = "—", cooler = "待核对", watts = "—", sensors = "等待连接"
    var dock = "底座状态未知", charger = "等待连接"
    var states = [String](repeating: "—", count: 4)
    var powers = [String](repeating: "—", count: 4)
    var micPower: String { battery.map { "\($0)%" } ?? "—" }
    var accessibility: String {
        "DeskLink，黑鲨\(cooler)，麦克风" + (battery.map { "电量 \($0)%" } ?? "电量未知")
    }

    init(_ s: Snapshot, now: TimeInterval = Date().timeIntervalSince1970) {
        func fresh(_ stamp: Double?, _ limit: Double = 35) -> Bool {
            guard let t = stamp else { return false }
            return (0...limit).contains(now - t)
        }
        let ssd = fresh(s.ssd_at), power = fresh(s.power_at)
        if ssd, let temp = s.disk, (0...125).contains(temp) { disk = "\(temp) °C" }
        let reported = s.charger ?? ""
        if power, !reported.contains("麦克风离线"), let level = s.mic, (0...100).contains(level) {
            battery = level
        }
        let online = ["已连接", "麦克风离线或电量未知", "C2 输出待核对", "C2 已有定时，暂缓切换"]
        let link = power && online.contains(reported) && s.mask != nil && s.ports?.isEmpty == false
        let ports = (1...4).map { link ? Port(s.ports?[String($0)], s.mask, $0) : nil }
        let c3 = ports[2], usb = ports[3]
        let shared = c3?.status == 17 || usb?.status == 17
        if link {
            charger = ports.contains(where: { $0 == nil }) ? "部分读数缺失" : "已连接"
            for (i, p) in ports.enumerated() {
                guard let p else { continue }
                states[i] = p.state
                powers[i] = p.power
            }
            if let p = ports[1], p.enabled == s.c2, s.charger != "C2 输出待核对" {
                dock = !p.enabled && p.empty ? "底座已断电" :
                    (p.enabled && p.volts >= 4 && p.status == 1 ? "底座供电中" : "底座待核对")
            } else { dock = "底座待核对"; states[1] = "待核对" }
            if s.charger?.contains("已有定时") == true { charger = "已连接 · C2 定时中" }
            if shared {
                // 两个端口可能返回同一总功率。相互矛盾的合计不择一冒充单口。
                let totals = Set([c3, usb].compactMap { $0?.status == 17 ? $0?.power : nil })
                powers[2] = "合并计量"
                powers[3] = totals.count == 1 ? "共 " + totals.first! : "合计待核对"
            } else if c3 != nil, let a = usb { watts = a.power }
        } else if power && s.charger == "尚未绑定酷态科" { charger = "未绑定" }
        else if s.power_at != nil { charger = power ? "等待重连" : "数据已过期" }

        let waiting = s.cooling?.hasPrefix("等待") == true || s.cooling?.contains("旧屏幕程序") == true
        guard ssd, s.active == true, !waiting, let cold = s.cold, let hot = s.hot,
              let target = s.target, (-128...127).contains(cold), (-128...127).contains(hot) else {
            cooler = ssd && s.active == false ? "已暂停" : "等待连接"
            if !ssd && s.ssd_at != nil { sensors = "数据已过期" }
            else if ssd { sensors = "冷面 —   ·   散热侧 —" }
            return
        }
        sensors = "已连接   ·   冷面 \(cold) °C   ·   散热侧 \(hot) °C"
        // 最新功率帧可能晚于上一次温控核对。新帧不符时立即撤回已确认的扇叶状态。
        guard !shared, fresh(s.power_at, 25), let c = c3, c.empty, c.status == 0,
              let a = usb, a.enabled, a.status == 1, a.volts >= 4 else {
            if shared { cooler = "合并计量" }
            return
        }
        let compatible = target ? (4...8.5).contains(a.watts) : a.watts <= 1
        guard s.matched == true && compatible else {
            if s.matched == false { cooler = "功率不符" }
            return
        }
        fan = target ? .running : .stopped
        cooler = target ? "工作中" : "已关闭"
    }
}

// 模板图按系统菜单栏前景色显示。电量条使用同一坐标系，始终位于扇叶下方。
func statusImage(_ fan: Fan, _ battery: Int?) -> NSImage {
    let symbol = NSImage(systemSymbolName: fan.symbol, accessibilityDescription: nil)?
        .withSymbolConfiguration(.init(pointSize: 15, weight: .regular))
    let image = NSImage(size: NSSize(width: 22, height: 21), flipped: false) { _ in
        symbol?.draw(in: NSRect(x: 2, y: 5, width: 18, height: 16))
        NSColor.black.set()
        let bar = NSBezierPath(roundedRect: NSRect(x: 2.5, y: 0.5, width: 17, height: 3),
                               xRadius: 1, yRadius: 1)
        bar.lineWidth = 1
        bar.stroke()
        if let level = battery {
            let fill = CGFloat(level) * 16 / 100
            NSRect(x: 3, y: 1, width: fill, height: 2).fill()
        } else {
            let slash = NSBezierPath()
            slash.lineWidth = 1.4
            slash.move(to: NSPoint(x: 9, y: 0))
            slash.line(to: NSPoint(x: 13, y: 4))
            slash.stroke()
        }
        return true
    }
    image.isTemplate = true
    return image
}

// 信息使用原生标签，菜单保持展开时原位刷新，操作项交给 NSMenu 处理。
final class StatusPanel: NSView {
    override var isFlipped: Bool { true }
    private var fields = [String: NSTextField]()
    private let blades = NSImageView()
    private var previous: Readout?

    init() {
        super.init(frame: NSRect(x: 0, y: 0, width: 336, height: 301))
        func label(_ key: String, _ text: String, _ x: CGFloat, _ y: CGFloat,
                   _ width: CGFloat, _ style: Int = 0, right: Bool = false) {
            let f = NSTextField(labelWithString: text)
            f.frame = NSRect(x: x, y: y, width: width, height: 20)
            f.alignment = right ? .right : .left
            if style == 2 { f.font = .monospacedDigitSystemFont(ofSize: 14, weight: .semibold) }
            else { f.font = .systemFont(ofSize: style == 1 ? 12 : 13, weight: style == 3 ? .semibold : .regular) }
            f.textColor = style == 1 ? .secondaryLabelColor : .labelColor
            f.lineBreakMode = .byTruncatingTail
            addSubview(f)
            fields[key] = f
        }
        func device(_ name: String, _ symbol: String, _ y: CGFloat, _ image: NSImageView = NSImageView()) {
            image.frame = NSRect(x: 13, y: y - 1, width: 21, height: 19)
            image.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
            image.contentTintColor = .labelColor
            image.setAccessibilityElement(false)
            addSubview(image)
            label(name, name, 42, y, 136, 3)
        }
        for y in [37, 96, 155] {
            let line = NSBox(frame: NSRect(x: 14, y: y, width: 308, height: 1))
            line.boxType = .separator
            addSubview(line)
        }
        device("硬盘  SN850X", "externaldrive", 10)
        label("drive", "", 177, 11, 72, 1, right: true)
        label("disk", "", 250, 9, 74, 2, right: true)
        device("黑鲨散热器", "fanblades", 48, blades)
        label("cooler", "", 164, 49, 85, 0, right: true)
        label("watts", "", 250, 47, 74, 2, right: true)
        label("sensors", "", 42, 70, 282, 1)
        device("DJI Mic Mini", "mic", 107)
        label("mic", "", 166, 108, 83, 1, right: true)
        label("level", "", 250, 106, 74, 2, right: true)
        label("dock", "", 42, 129, 282, 1)
        device("酷态科 10 号 Ultra", "powerplug", 166)
        label("charger", "", 177, 167, 147, 1, right: true)
        for (i, port) in ["C1", "C2", "C3", "USB-A"].enumerated() {
            let y = CGFloat(195 + 26 * i)
            label(port, port, 42, y, 49, 3)
            label("name\(i)", ["手机线", "大疆底座", "预留", "黑鲨"][i], 99, y, 77)
            label("state\(i)", "", 177, y + 1, 72, 1, right: true)
            label("power\(i)", "", 250, y, 74, 0, right: true)
        }
    }

    required init?(coder: NSCoder) { nil }

    func render(_ value: Readout) {
        if previous == value { return }
        previous = value
        fields["disk"]?.stringValue = value.disk
        fields["drive"]?.stringValue = value.disk == "—" ? "未读到" : "已连接"
        fields["cooler"]?.stringValue = value.cooler
        fields["watts"]?.stringValue = value.watts
        fields["sensors"]?.stringValue = value.sensors
        fields["mic"]?.stringValue = value.battery == nil ? "离线或未知" : "已连接"
        fields["level"]?.stringValue = value.micPower
        fields["dock"]?.stringValue = value.dock
        fields["charger"]?.stringValue = value.charger
        blades.image = NSImage(systemSymbolName: value.fan.symbol, accessibilityDescription: nil)
        for i in 0..<4 {
            fields["state\(i)"]?.stringValue = value.states[i]
            fields["power\(i)"]?.stringValue = value.powers[i]
            fields["power\(i)"]?.font = .monospacedDigitSystemFont(ofSize: 13, weight: .medium)
        }
    }
}
