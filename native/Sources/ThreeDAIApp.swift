import SwiftUI

@main
struct ThreeDAIApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var store = EngineStore()

    var body: some Scene {
        WindowGroup("3DAI") {
            ContentView()
                .environmentObject(store)
                .frame(minWidth: 1080, minHeight: 700)
                .task { await store.boot() }
        }
        .windowToolbarStyle(.unified)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("Go") {
                Button("Studio") { store.section = .studio }
                    .keyboardShortcut("1", modifiers: [.command])
                Button("Library") { store.section = .library }
                    .keyboardShortcut("2", modifiers: [.command])
                Button("Convert") { store.section = .convert }
                    .keyboardShortcut("3", modifiers: [.command])
                Button("Settings") { store.section = .settings }
                    .keyboardShortcut(",", modifiers: [.command])
            }
            CommandMenu("Model") {
                if store.section == .convert {
                    Button("Convert") {
                        Task { await store.convert() }
                    }
                    .keyboardShortcut(.return, modifiers: [.command])
                    .disabled(store.attached.isEmpty || store.busy || store.state != .ready)
                } else {
                    Button("Generate") {
                        Task { await store.generate() }
                    }
                    .keyboardShortcut(.return, modifiers: [.command])
                    .disabled(store.busy || store.state != .ready)
                }
                Button("Reveal data folder") {
                    NSWorkspace.shared.activateFileViewerSelecting([EngineStore.dataDirectory()])
                }
                .keyboardShortcut("r", modifiers: [.command, .shift])
            }
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }
}
