import SwiftUI

/// Who is signed in, and what they chose. It lives only as long as the app
/// runs: there is no server and nothing is stored.
final class Session: ObservableObject {
    @Published private(set) var name: String?
    @Published private(set) var email = ""
    @Published private(set) var favorites: Set<String> = ["aurora"]
    @Published var notifications = true
    @Published var haptics = true
    @Published var weeklySummary = false

    var isSignedIn: Bool { name != nil }

    var initials: String {
        let words = (name ?? "Guest").split(separator: " ")
        return words.prefix(2).compactMap { $0.first }.map { String($0).uppercased() }.joined()
    }

    /// Signs in with whatever was typed. Nothing is checked.
    func signIn(email typed: String) {
        let trimmed = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        email = trimmed.isEmpty ? "guest@example.com" : trimmed
        let handle = email.split(separator: "@").first.map(String.init) ?? "guest"
        let words = handle
            .split(whereSeparator: { ".-_".contains($0) })
            .map { $0.prefix(1).uppercased() + $0.dropFirst().lowercased() }
        name = words.isEmpty ? "Guest" : words.joined(separator: " ")
    }

    func signOut() {
        name = nil
    }

    func isFavorite(_ place: Place) -> Bool {
        favorites.contains(place.id)
    }

    func toggleFavorite(_ place: Place) {
        if favorites.contains(place.id) {
            favorites.remove(place.id)
        } else {
            favorites.insert(place.id)
        }
    }
}
