import SwiftUI

/// One step of a build, as the terminal lists it.
struct BuildStep: Identifiable {
    let name: String
    /// What the step takes on a Mac, in seconds.
    let seconds: Int
    /// How long this app pretends it takes.
    let pause: Double

    var id: String { name }

    static let all = [
        BuildStep(name: "Start macOS runner", seconds: 6, pause: 0.9),
        BuildStep(name: "Check out source", seconds: 2, pause: 0.5),
        BuildStep(name: "Generate Xcode project", seconds: 4, pause: 0.6),
        BuildStep(name: "Pick a simulator", seconds: 3, pause: 0.5),
        BuildStep(name: "Compile", seconds: 31, pause: 1.6),
        BuildStep(name: "Boot simulator", seconds: 48, pause: 1.3),
        BuildStep(name: "Install and launch", seconds: 22, pause: 0.9),
        BuildStep(name: "Capture screenshot", seconds: 9, pause: 0.6),
    ]

    /// The step that fails when the build is broken on purpose.
    static let breaking = 4
}

/// Where the pretend build stands.
enum BuildState: Equatable {
    case idle
    /// Waiting for GitHub to hand out a Mac.
    case waiting
    /// A Mac is at work on the step with this number.
    case running(Int)
    case succeeded
    /// Failed at the step with this number.
    case failed(Int)

    var isBusy: Bool {
        switch self {
        case .waiting, .running: return true
        default: return false
        }
    }

    /// How many steps are done.
    var finished: Int {
        switch self {
        case .idle, .waiting: return 0
        case .running(let step), .failed(let step): return step
        case .succeeded: return BuildStep.all.count
        }
    }
}

/// A build that has ended.
struct BuildRecord: Identifiable {
    let number: Int
    let succeeded: Bool
    let seconds: Int
    let when: String

    var id: Int { number }

    var duration: String { "\(seconds / 60)m \(String(format: "%02d", seconds % 60))s" }

    /// What was there before the first build made here.
    static let earlier = [
        BuildRecord(number: 12, succeeded: true, seconds: 161, when: "Yesterday"),
        BuildRecord(number: 11, succeeded: false, seconds: 47, when: "Yesterday"),
        BuildRecord(number: 10, succeeded: true, seconds: 174, when: "Monday"),
    ]
}

/// Everything the app remembers while it is open. Nothing is stored and
/// nothing leaves the phone: this is a demo, and its builds are pretend.
@MainActor
final class Session: ObservableObject {
    @Published var isSignedIn = false
    /// What was typed when signing in. Empty for a guest.
    @Published var email = ""
    @Published var pinned: Set<String> = ["build", "sim"]
    @Published var notifications = true
    @Published var sounds = false
    @Published var weeklySummary = true

    @Published var build = BuildState.idle
    @Published var builds = BuildRecord.earlier
    /// Whether the next build fails, to see what that looks like.
    @Published var breaksNext = false

    private var running: Task<Void, Never>?

    /// A name made from the part of the address before the @.
    var name: String? {
        let local = email.split(separator: "@").first.map(String.init) ?? ""
        let words = local
            .split(whereSeparator: { !$0.isLetter && !$0.isNumber })
            .map { $0.prefix(1).uppercased() + String($0.dropFirst()) }
        return words.isEmpty ? nil : words.joined(separator: " ")
    }

    var initials: String {
        let letters = (name ?? "Guest").split(separator: " ").prefix(2).compactMap(\.first)
        return String(letters).uppercased()
    }

    /// Anything is accepted: this app has no accounts.
    func signIn(email: String) {
        self.email = email.trimmingCharacters(in: .whitespaces)
        isSignedIn = true
    }

    func signOut() {
        running?.cancel()
        build = .idle
        isSignedIn = false
        email = ""
    }

    func isPinned(_ command: Command) -> Bool {
        pinned.contains(command.id)
    }

    func togglePin(_ command: Command) {
        if pinned.contains(command.id) {
            pinned.remove(command.id)
        } else {
            pinned.insert(command.id)
        }
    }

    var succeededCount: Int { builds.filter(\.succeeded).count }

    var fastest: String {
        builds.filter(\.succeeded).min { $0.seconds < $1.seconds }?.duration ?? "-"
    }

    /// Plays a build from the wait for a Mac to its result.
    func startBuild() {
        guard !build.isBusy else { return }
        let breaks = breaksNext
        running = Task {
            build = .waiting
            try? await Task.sleep(for: .seconds(1.4))
            var seconds = 0
            for (index, step) in BuildStep.all.enumerated() {
                if Task.isCancelled { return }
                build = .running(index)
                try? await Task.sleep(for: .seconds(step.pause))
                if Task.isCancelled { return }
                if breaks && index == BuildStep.breaking {
                    finish(succeeded: false, seconds: seconds + 14, state: .failed(index))
                    return
                }
                seconds += step.seconds
            }
            finish(succeeded: true, seconds: seconds, state: .succeeded)
        }
    }

    private func finish(succeeded: Bool, seconds: Int, state: BuildState) {
        let number = (builds.first?.number ?? 0) + 1
        builds.insert(
            BuildRecord(number: number, succeeded: succeeded, seconds: seconds, when: "Just now"),
            at: 0
        )
        build = state
        breaksNext = false
    }
}
