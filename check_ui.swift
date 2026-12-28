import AppKit

// 仅用合成快照和不显示的窗口。测试不编入应用，也不加载授权与控制模块。
@main
struct MenuTests {
    static func main() throws {
        _ = NSApplication.shared
        let input = """
        {"ssd_at":999,"power_at":996,"active":true,"target":false,"matched":true,"mic":60,
         "disk":50,"cold":43,"hot":26,"charger":"已连接","c2":true,"mask":15,
         "ports":{"1":[0,0,0,0],"2":[5.1,0.1,0.5,1],"3":[0,0,0,0],"4":[5.1,0.1,0.5,1]}}
        """
        let baseline = try JSONDecoder().decode(Snapshot.self, from: Data(input.utf8))
        func model(_ change: (inout Snapshot) -> Void = { _ in }) -> Readout {
            var s = baseline
            change(&s)
            return Readout(s, now: 1000)
        }
        let off = model()
        let on = model {
            $0.ports?["4"] = [5.1,1.2,6.1,1]
            $0.ports?["1"] = [9,2,18,1]
            $0.ports?["2"] = [0,0,0,0]
            $0.mask = 13
            $0.target = true
            $0.c2 = false
            $0.mic = 80
            $0.cold = 31
            $0.hot = 35
        }
        let combined = model {
            $0.ports?["3"] = [5.1,2,10.2,17]
            $0.ports?["4"] = [5.1,2,10.2,17]
        }
        let none = model { $0.ssd_at = 930; $0.power_at = 930 }
        precondition(off.fan == .stopped && off.battery == 60 && off.watts == "0.5 W")
        precondition(on.fan == .running && on.dock == "底座已断电" && on.powers[0] == "18.0 W")
        precondition(combined.fan == .unknown && combined.watts == "—")
        precondition(combined.powers.joined().components(separatedBy: "10.2 W").count == 2)
        precondition(none.fan == .unknown && none.battery == nil && none.disk == "—")
        precondition(model { $0.ssd_at = 930 }.battery == 60)
        precondition(model { $0.power_at = 955 }.disk == "50 °C")
        precondition(model { $0.power_at = 1010 }.battery == nil)
        precondition(model { $0.mic = 0 }.battery == 0 && model { $0.mic = 101 }.battery == nil)
        for bad in [model { $0.matched = nil }, model { $0.matched = false }, model { $0.cold = nil },
                    model { $0.target = true }, model { $0.ports?["4"] = [5,1,5,1] },
                    model { $0.active = false }, model { $0.mask = 7 }, model { $0.power_at = 970 },
                    model { $0.ports?["3"] = nil }, model { $0.ports?["4"] = [] }] {
            precondition(bad.fan == .unknown)
        }
        let panel = StatusPanel()
        let window = NSWindow(contentRect: panel.bounds, styleMask: .borderless, backing: .buffered, defer: false)
        window.contentView = panel
        let dir = URL(fileURLWithPath: CommandLine.arguments[1])
        func png(_ name: String, _ bitmap: NSBitmapImageRep) throws {
            try bitmap.representation(using: .png, properties: [:])!.write(to: dir.appendingPathComponent(name+".png"))
        }
        for (name, value, dark) in [("off", off, false), ("on", on, true),
                                    ("combined", combined, false), ("unknown", none, true)] {
            window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            window.backgroundColor = .windowBackgroundColor
            panel.render(value)
            panel.layoutSubtreeIfNeeded()
            for case let f as NSTextField in panel.subviews {
                precondition(f.intrinsicContentSize.width <= f.frame.width + 1, "文字超宽 " + f.stringValue)
            }
            let rep = panel.bitmapImageRepForCachingDisplay(in: panel.bounds)!
            panel.cacheDisplay(in: panel.bounds, to: rep)
            let image = NSImage(size: rep.size)
            image.addRepresentation(rep)
            let canvas = panel.bitmapImageRepForCachingDisplay(in: panel.bounds)!
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: canvas)
            NSColor(white: dark ? 0.15 : 0.97, alpha: 1).setFill()
            panel.bounds.fill()
            image.draw(in: panel.bounds)
            NSGraphicsContext.restoreGraphicsState()
            try png(name, canvas)
        }
        for scale in [1, 2, 6] {
            let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 174*scale, pixelsHigh: 27*scale,
                bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
            rep.size = NSSize(width: 174, height: 27)
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
            NSColor.white.setFill()
            NSRect(origin: .zero, size: rep.size).fill()
            for (i, pair) in [(Fan.stopped, 0 as Int?), (.running, 30), (.stopped, 50),
                               (.running, 80), (.stopped, 100), (.unknown, nil)].enumerated() {
                let im = statusImage(pair.0, pair.1)
                precondition(im.isTemplate && im.size.height <= 22)
                im.draw(at: NSPoint(x: 4 + i*29, y: 3), from: .zero, operation: .sourceOver, fraction: 1)
            }
            NSGraphicsContext.restoreGraphicsState()
            try png("icons-\(scale)", rep)
        }
        print("菜单数据、布局与模板图离线验证通过")
    }
}
