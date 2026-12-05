import SwiftUI

/// Something to browse. The app's content is made up and built in.
struct Place: Identifiable, Hashable {
    let id: String
    let title: String
    let subtitle: String
    let symbol: String
    let top: Color
    let bottom: Color
    let about: String
    let minutes: Int

    var gradient: LinearGradient {
        LinearGradient(colors: [top, bottom], startPoint: .topLeading, endPoint: .bottomTrailing)
    }

    static let all: [Place] = [
        Place(
            id: "aurora", title: "Aurora", subtitle: "Night skies in the north", symbol: "sparkles",
            top: Color(red: 0.10, green: 0.75, blue: 0.62), bottom: Color(red: 0.28, green: 0.22, blue: 0.78),
            about: "Curtains of green and violet light, best seen on a cold, clear night far from any town.",
            minutes: 12
        ),
        Place(
            id: "summit", title: "Summit", subtitle: "Above the tree line", symbol: "mountain.2.fill",
            top: Color(red: 0.36, green: 0.55, blue: 0.95), bottom: Color(red: 0.14, green: 0.20, blue: 0.52),
            about: "Thin air, long views and a path that keeps going up after you think it has stopped.",
            minutes: 18
        ),
        Place(
            id: "tide", title: "Tide", subtitle: "Where the sea comes in", symbol: "water.waves",
            top: Color(red: 0.05, green: 0.68, blue: 0.90), bottom: Color(red: 0.03, green: 0.32, blue: 0.62),
            about: "Twice a day the water takes the beach back. Bring shoes you do not mind getting wet.",
            minutes: 9
        ),
        Place(
            id: "canopy", title: "Canopy", subtitle: "Under old trees", symbol: "tree.fill",
            top: Color(red: 0.30, green: 0.72, blue: 0.36), bottom: Color(red: 0.07, green: 0.36, blue: 0.30),
            about: "Soft ground, filtered light and the sound of something small moving in the leaves.",
            minutes: 15
        ),
        Place(
            id: "dune", title: "Dune", subtitle: "Sand as far as you can see", symbol: "sun.max.fill",
            top: Color(red: 0.98, green: 0.66, blue: 0.24), bottom: Color(red: 0.86, green: 0.30, blue: 0.24),
            about: "Warm by day and cold by night, with ridges the wind redraws while you sleep.",
            minutes: 21
        ),
        Place(
            id: "skyline", title: "Skyline", subtitle: "The city after dark", symbol: "building.2.fill",
            top: Color(red: 0.86, green: 0.32, blue: 0.62), bottom: Color(red: 0.34, green: 0.16, blue: 0.56),
            about: "Ten thousand lit windows, a river of tail lights and one rooftop with a good view.",
            minutes: 7
        ),
    ]
}

/// Something that happened lately, for the list on the home screen.
struct Activity: Identifiable {
    let id: String
    let symbol: String
    let title: String
    let detail: String
    let time: String
    let color: Color

    static let recent: [Activity] = [
        Activity(id: "a", symbol: "sparkles", title: "Aurora", detail: "Finished in 12 minutes",
                 time: "2h ago", color: Color(red: 0.10, green: 0.75, blue: 0.62)),
        Activity(id: "b", symbol: "flame.fill", title: "Streak", detail: "Twelve days in a row",
                 time: "Today", color: Color(red: 0.98, green: 0.55, blue: 0.20)),
        Activity(id: "c", symbol: "water.waves", title: "Tide", detail: "Saved for later",
                 time: "Yesterday", color: Color(red: 0.05, green: 0.68, blue: 0.90)),
        Activity(id: "d", symbol: "star.fill", title: "New this week", detail: "Two more places to see",
                 time: "Mon", color: Color(red: 0.95, green: 0.78, blue: 0.25)),
    ]
}
