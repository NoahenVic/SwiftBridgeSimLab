import SwiftUI

/// The first tab: a build to run, and the builds that came before it.
struct TodayView: View {
    @EnvironmentObject private var session: Session
    @State private var mascot = Mascot()

    private var greeting: String {
        switch Calendar.current.component(.hour, from: Date()) {
        case 5..<12: return "Good morning"
        case 12..<18: return "Good afternoon"
        default: return "Good evening"
        }
    }

    /// What the terminal says under the mascot.
    private var status: String {
        switch session.build {
        case .idle: return "$ swiftbridge build"
        case .waiting: return "› Waiting for a macOS runner"
        case .running(let step): return "› \(BuildStep.all[step].name)"
        case .succeeded: return "✓ Build succeeded"
        case .failed: return "✗ Build failed  1 error"
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(greeting)
                            .font(.subheadline.weight(.semibold))
                            .opacity(0.85)
                        Text(session.name ?? "Guest")
                            .font(.largeTitle.bold())
                    }

                    console
                    controls
                    tiles

                    Text("Earlier builds")
                        .font(.title3.bold())
                    VStack(spacing: 0) {
                        ForEach(session.builds) { record in
                            BuildRow(record: record)
                            if record.id != session.builds.last?.id {
                                Divider().overlay(.white.opacity(0.15)).padding(.leading, 58)
                            }
                        }
                    }
                    .glass(cornerRadius: 26)

                    Text("These builds are pretend. The real ones run on a Mac at GitHub, started from your own terminal.")
                        .font(.footnote)
                        .opacity(0.8)
                }
                .padding(.horizontal, 20)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .foregroundStyle(.white)
            }
            .background(Sky())
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    AppMark(size: 30)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        session.notifications.toggle()
                    } label: {
                        Image(systemName: session.notifications ? "bell.fill" : "bell.slash")
                    }
                }
            }
            .onChange(of: session.build) { _, state in
                react(to: state)
            }
            .onAppear {
                react(to: session.build)
            }
        }
    }

    /// The mascot in its terminal, with the build's steps as they finish.
    private var console: some View {
        Terminal {
            VStack(alignment: .leading, spacing: 5) {
                MascotView(mascot: mascot)
                    .padding(.bottom, 6)
                ForEach(Array(BuildStep.all.enumerated()), id: \.offset) { index, step in
                    if index < session.build.finished {
                        TerminalLine(text: line(for: step))
                            .transition(.opacity)
                    }
                }
                if case .failed(let step) = session.build {
                    TerminalLine(text: "✗ \(BuildStep.all[step].name)")
                    TerminalLine(text: "  ContentView.swift:12:14: error:")
                    TerminalLine(text: "  cannot find 'tittle' in scope")
                }
                TerminalLine(text: status)
            }
            .animation(.easeOut(duration: 0.2), value: session.build)
        }
    }

    private var controls: some View {
        GlassGroup(spacing: 10) {
            HStack(spacing: 10) {
                Button {
                    session.startBuild()
                } label: {
                    Label(session.build.isBusy ? "Building" : "Run a build", systemImage: "hammer.fill")
                        .font(.headline)
                        .foregroundStyle(Color.ink)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 6)
                }
                .prominentButton()
                .disabled(session.build.isBusy)

                Button {
                    session.breaksNext.toggle()
                } label: {
                    Label(
                        session.breaksNext ? "Will fail" : "Break it",
                        systemImage: session.breaksNext ? "xmark.octagon.fill" : "ladybug.fill"
                    )
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(session.breaksNext ? Color(red: 1.0, green: 0.62, blue: 0.58) : .white)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 13)
                }
                .buttonStyle(.plain)
                .glass(cornerRadius: 22, interactive: true)
                .disabled(session.build.isBusy)
            }
        }
    }

    private var tiles: some View {
        GlassGroup(spacing: 12) {
            HStack(spacing: 12) {
                tile(symbol: "hammer.fill", value: "\(session.builds.count)", label: "Builds")
                tile(symbol: "checkmark.seal.fill", value: "\(session.succeededCount)", label: "Succeeded")
                tile(symbol: "bolt.fill", value: session.fastest, label: "Fastest")
            }
        }
    }

    private func tile(symbol: String, value: String, label: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Image(systemName: symbol)
                .font(.title3)
            Text(value)
                .font(.title3.bold())
                .monospacedDigit()
                .contentTransition(.numericText())
            Text(label)
                .font(.caption)
                .opacity(0.85)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .glass(cornerRadius: 22)
    }

    /// A finished step as the terminal prints it: its name, then its time.
    private func line(for step: BuildStep) -> String {
        let name = step.name.padding(toLength: 24, withPad: " ", startingAt: 0)
        return "✓ \(name) \(step.seconds)s"
    }

    /// The mascot follows the build, as it does in the terminal: amber while
    /// it waits for a Mac, blue with light running up it while the Mac
    /// works, then green or red.
    private func react(to state: BuildState) {
        switch state {
        case .idle:
            mascot.working = false
            mascot.feel(.calm)
        case .waiting:
            mascot.working = true
            mascot.feel(.waiting)
        case .running:
            mascot.working = true
            mascot.feel(.calm)
        case .succeeded:
            mascot.working = false
            mascot.feel(.success)
        case .failed:
            mascot.working = false
            mascot.feel(.failure)
        }
    }
}

/// One line of the list of earlier builds.
struct BuildRow: View {
    let record: BuildRecord

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: record.succeeded ? "checkmark" : "xmark")
                .font(.subheadline.weight(.bold))
                .frame(width: 34, height: 34)
                .background(
                    (record.succeeded ? Mood.success : Mood.failure).accent.opacity(0.9),
                    in: RoundedRectangle(cornerRadius: 11, style: .continuous)
                )
            VStack(alignment: .leading, spacing: 2) {
                Text("Build #\(record.number)")
                    .font(.subheadline.weight(.semibold))
                Text(record.succeeded ? "Succeeded in \(record.duration)" : "Failed after \(record.duration)")
                    .font(.caption)
                    .opacity(0.85)
            }
            Spacer(minLength: 8)
            Text(record.when)
                .font(.caption)
                .opacity(0.75)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
    }
}
