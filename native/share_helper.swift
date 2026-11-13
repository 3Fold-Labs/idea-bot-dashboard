// Shows the macOS share menu for a card file saved in the dashboard's share outbox.
// Usage: ideas-share-helper [--check] <outbox-dir> <file>
import AppKit

func fail(_ m: String) -> Never { FileHandle.standardError.write((m + "\n").data(using: .utf8)!); exit(2) }
var args = Array(CommandLine.arguments.dropFirst())
let check = args.first == "--check"
if check { args.removeFirst() }
guard args.count == 2 else { fail("usage: ideas-share-helper [--check] <outbox-dir> <file>") }
let outbox = URL(fileURLWithPath: args[0]).resolvingSymlinksInPath().standardizedFileURL
let file = URL(fileURLWithPath: args[1]).resolvingSymlinksInPath().standardizedFileURL
guard file.pathExtension.lowercased() == "html",
      file.deletingLastPathComponent().deletingLastPathComponent().path == outbox.path,
      let attrs = try? FileManager.default.attributesOfItem(atPath: file.path),
      (attrs[.type] as? FileAttributeType) == .typeRegular else { fail("refused: not a card file in the share outbox") }

if check {
    let names = NSSharingService.sharingServices(forItems: [file]).map { $0.title }
    print("file \(file.lastPathComponent) bytes \((attrs[.size] as? NSNumber)?.intValue ?? -1)")
    print("services \(names.count): " + names.joined(separator: " | "))
    exit(names.isEmpty ? 1 : 0)
}

final class Delegate: NSObject, NSApplicationDelegate, NSSharingServicePickerDelegate, NSSharingServiceDelegate {
    var window: NSWindow!
    func applicationDidFinishLaunching(_ n: Notification) {
        let p = NSEvent.mouseLocation
        window = NSWindow(contentRect: NSRect(x: p.x - 1, y: p.y - 1, width: 2, height: 2), styleMask: [.borderless], backing: .buffered, defer: false)
        window.isOpaque = false; window.backgroundColor = .clear; window.level = .floating
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        let picker = NSSharingServicePicker(items: [file])
        picker.delegate = self
        picker.show(relativeTo: window.contentView!.bounds, of: window.contentView!, preferredEdge: .minY)
        DispatchQueue.main.asyncAfter(deadline: .now() + 900) { NSApp.terminate(nil) }
    }
    func sharingServicePicker(_ p: NSSharingServicePicker, delegateFor s: NSSharingService) -> NSSharingServiceDelegate? { self }
    func sharingServicePicker(_ p: NSSharingServicePicker, didChoose s: NSSharingService?) {
        if s == nil { done("cancelled") } else { print("picked \(s!.title)") }
    }
    func sharingService(_ s: NSSharingService, didShareItems items: [Any]) { done("shared") }
    func sharingService(_ s: NSSharingService, didFailToShareItems items: [Any], error: Error) { done("failed") }
    func done(_ how: String) {
        print(how)
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { NSApp.terminate(nil) }
    }
}
let app = NSApplication.shared
let d = Delegate()
app.delegate = d
app.setActivationPolicy(.accessory)
app.run()
