import SwiftUI

/// One of SwiftBridge's commands, as this app describes it.
struct Command: Identifiable, Hashable {
    /// The word typed after `swiftbridge`.
    let id: String
    let title: String
    let symbol: String
    let summary: String
    /// What it looks like in a terminal: lines that start with "$ " are
    /// typed, the others are what comes back.
    let example: [String]
    let notes: [String]

    static let all = [
        Command(
            id: "create",
            title: "Start a new app",
            symbol: "plus.app.fill",
            summary: "Writes a SwiftUI project that is ready to build.",
            example: [
                "$ swiftbridge create MyApp",
                "✓ Created MyApp",
                "› Bundle identifier  com.example.MyApp",
            ],
            notes: [
                "You get the app's source, an XcodeGen project.yml and a GitHub Actions workflow. There is no Xcode project to keep: the Mac generates it.",
                "Leave the name out and it asks for it, and for the folder the app goes in.",
                "Nothing is sent to GitHub until the first build.",
            ]
        ),
        Command(
            id: "build",
            title: "Build on a Mac",
            symbol: "hammer.fill",
            summary: "Compiles your app on a macOS runner and shows it running.",
            example: [
                "$ swiftbridge build",
                "✓ Source synced  2 files changed",
                "✓ Compile                        31s",
                "✓ Boot simulator                 48s",
                "✓ Build succeeded",
            ],
            notes: [
                "Your changes are committed and pushed, and the workflow runs on one of GitHub's Macs.",
                "It brings back a screenshot of the app in the iOS Simulator, and the app itself.",
                "When the code does not compile, the errors are shown with their file and line.",
            ]
        ),
        Command(
            id: "sim",
            title: "A live simulator",
            symbol: "iphone",
            summary: "The iOS Simulator in your browser, to see and to touch.",
            example: [
                "$ swiftbridge sim",
                "✓ Simulator ready  iPhone 17 Pro",
                "› Viewer  http://127.0.0.1:…",
            ],
            notes: [
                "Click to tap, drag to swipe, scroll with the wheel and type on your own keyboard.",
                "Save a file and the app is rebuilt on the same Mac, usually within a minute.",
                "A session closes after 10 minutes unless you ask for more, and after 30 at most.",
            ]
        ),
        Command(
            id: "device",
            title: "Choose the simulator",
            symbol: "apps.iphone",
            summary: "Picks the iPhone or iPad your app runs on.",
            example: [
                "$ swiftbridge device \"iPhone 17 Pro\"",
                "✓ MyApp now runs on iPhone 17 Pro",
            ],
            notes: [
                "Without a name it offers a list: the simulators the Mac reported at your last build.",
                "If a Mac does not have the one you chose, it runs its newest iPhone Pro and says so.",
            ]
        ),
        Command(
            id: "doctor",
            title: "Check your machine",
            symbol: "stethoscope",
            summary: "Looks at your tools, your GitHub sign-in and your project.",
            example: [
                "$ swiftbridge doctor",
                "✓ git",
                "✓ GitHub CLI",
                "✓ Signed in",
                "✓ Ready to build",
            ],
            notes: [
                "SwiftBridge needs git and the GitHub CLI, and nothing else.",
                "Whatever is missing is marked, with how to put it right.",
            ]
        ),
        Command(
            id: "update",
            title: "Get the newest version",
            symbol: "arrow.down.circle.fill",
            summary: "Replaces SwiftBridge with the latest release.",
            example: [
                "$ swiftbridge update",
                "› Version 0.3.0 is out",
                "✓ Updated to 0.3.0",
            ],
            notes: [
                "Every download is checked against the release's SHA-256 list before it is used.",
                "An update that is cut off halfway is put right the next time SwiftBridge starts.",
            ]
        ),
        Command(
            id: "mcp",
            title: "For AI agents",
            symbol: "sparkles",
            summary: "Lets an AI agent build your app and use the simulator.",
            example: [
                "$ claude mcp add swiftbridge -- swiftbridge mcp",
            ],
            notes: [
                "A Model Context Protocol server. An agent can build, open a simulator, look at the screen, tap and type.",
                "After each change it makes, the agent rebuilds the app inside the open session and sees the result.",
                "The session's secret token stays inside SwiftBridge. The agent never gets it.",
            ]
        ),
    ]
}
