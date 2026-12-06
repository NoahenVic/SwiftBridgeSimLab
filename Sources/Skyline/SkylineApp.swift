import SwiftUI

@main
struct SkylineApp: App {
    init() {
        let colours: [String] = []
        print("Skyline: starting with", colours.count, "colours")
        _ = colours[2]
    }

    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}
