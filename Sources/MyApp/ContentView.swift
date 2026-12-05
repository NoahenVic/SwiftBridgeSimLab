import SwiftUI

/// The app's root: the sign-in screen, or the tabs once someone is in.
struct ContentView: View {
    @StateObject private var session = Session()

    var body: some View {
        ZStack {
            if session.isSignedIn {
                MainView()
                    .transition(.opacity.combined(with: .scale(scale: 1.04)))
            } else {
                LoginView()
                    .transition(.opacity)
            }
        }
        .environmentObject(session)
        .preferredColorScheme(.dark)
        .tint(Color(red: 1.0, green: 0.62, blue: 0.30))
    }
}

/// The three tabs. On iOS 26 the tab bar is Liquid Glass by itself.
struct MainView: View {
    var body: some View {
        TabView {
            HomeView()
                .tabItem { Label("Home", systemImage: "house.fill") }
            ExploreView()
                .tabItem { Label("Explore", systemImage: "square.grid.2x2.fill") }
            ProfileView()
                .tabItem { Label("Profile", systemImage: "person.fill") }
        }
    }
}
