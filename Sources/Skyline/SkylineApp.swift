import SwiftUI

@main
struct SkylineApp: App {
    init() {
        // For trying out what a crash looks like from outside: started with
        // SKYLINE_CRASH_AFTER set to a number of seconds, the app crashes by
        // itself that long after it starts, with its screen up.
        if let after = ProcessInfo.processInfo.environment["SKYLINE_CRASH_AFTER"], let seconds = Double(after) {
            DispatchQueue.main.asyncAfter(deadline: .now() + seconds) {
                let colours: [String] = []
                print("Skyline: crashing on request, with", colours[3])
            }
        }
    }

    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}
