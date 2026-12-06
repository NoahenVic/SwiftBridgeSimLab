import SwiftUI

/// The app's root: the welcome screen, or the tabs once someone is in.
struct ContentView: View {
    @StateObject private var session = Session()

    var body: some View {
        ZStack {
            if session.isSignedIn {
                MainView()
                    .transition(.opacity)
            } else {
                WelcomeView()
                    .transition(.opacity)
            }
        }
        .environmentObject(session)
        .preferredColorScheme(.dark)
        .tint(.white)
    }
}

/// The five tabs. On iOS 26 the tab bar is Liquid Glass by itself.
struct MainView: View {
    var body: some View {
        TabView {
            TodayView()
                .tabItem { Label("Today", systemImage: "house.fill") }
            CommandsView()
                .tabItem { Label("Commands", systemImage: "terminal.fill") }
            MascotLabView()
                .tabItem { Label("Mascot", systemImage: "wind") }
            NotesView()
                .tabItem { Label("Notes", systemImage: "note.text") }
            YouView()
                .tabItem { Label("You", systemImage: "person.fill") }
        }
    }
}
