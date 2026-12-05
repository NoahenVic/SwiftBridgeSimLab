import SwiftUI

/// The second tab: every command, with a search field.
struct CommandsView: View {
    @EnvironmentObject private var session: Session
    @State private var query = ""
    @State private var onlyPinned = false

    private var found: [Command] {
        Command.all.filter { command in
            let matches = query.isEmpty
                || command.id.localizedCaseInsensitiveContains(query)
                || command.title.localizedCaseInsensitiveContains(query)
                || command.summary.localizedCaseInsensitiveContains(query)
            return matches && (!onlyPinned || session.isPinned(command))
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                if found.isEmpty {
                    VStack(spacing: 10) {
                        Image(systemName: onlyPinned ? "pin.slash" : "magnifyingglass")
                            .font(.largeTitle)
                        Text(onlyPinned ? "Nothing pinned" : "No such command")
                            .font(.headline)
                        Text(onlyPinned ? "Open a command and tap Pin." : "Try another word.")
                            .font(.subheadline)
                            .opacity(0.85)
                    }
                    .foregroundStyle(.white)
                    .frame(maxWidth: .infinity)
                    .padding(.top, 80)
                } else {
                    VStack(spacing: 12) {
                        ForEach(found) { command in
                            NavigationLink(value: command) {
                                CommandRow(command: command, pinned: session.isPinned(command))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.horizontal, 20)
                    .padding(.vertical, 12)
                }
            }
            .background(Sky())
            .navigationTitle("Commands")
            .searchable(text: $query, prompt: "build, sim, doctor")
            .navigationDestination(for: Command.self) { command in
                CommandDetail(command: command)
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        withAnimation(.snappy) {
                            onlyPinned.toggle()
                        }
                    } label: {
                        Image(systemName: onlyPinned ? "pin.fill" : "pin")
                    }
                }
            }
        }
    }
}

/// One command in the list.
struct CommandRow: View {
    let command: Command
    var pinned = false

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: command.symbol)
                .font(.title3)
                .frame(width: 46, height: 46)
                .background(Color.terminal.opacity(0.75), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(command.id)
                        .font(.headline.monospaced())
                    if pinned {
                        Image(systemName: "pin.fill")
                            .font(.caption2)
                            .opacity(0.8)
                    }
                }
                Text(command.summary)
                    .font(.subheadline)
                    .opacity(0.88)
                    .multilineTextAlignment(.leading)
            }
            Spacer(minLength: 4)
            Image(systemName: "chevron.right")
                .font(.footnote.weight(.semibold))
                .opacity(0.6)
        }
        .padding(14)
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity, alignment: .leading)
        .glass(cornerRadius: 24, interactive: true)
    }
}

/// One command, opened.
struct CommandDetail: View {
    let command: Command
    @EnvironmentObject private var session: Session
    @State private var copied = false

    /// What is typed in the example, without the prompt.
    private var typed: String {
        let line = command.example.first { $0.hasPrefix("$ ") } ?? ""
        return String(line.dropFirst(2))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack(spacing: 14) {
                    Image(systemName: command.symbol)
                        .font(.system(size: 30, weight: .semibold))
                        .frame(width: 64, height: 64)
                        .glass(cornerRadius: 20)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(command.title)
                            .font(.title2.bold())
                        Text("swiftbridge \(command.id)")
                            .font(.subheadline.monospaced())
                            .opacity(0.85)
                    }
                }

                Text(command.summary)
                    .font(.body)

                Terminal(title: "PowerShell") {
                    VStack(alignment: .leading, spacing: 5) {
                        ForEach(command.example, id: \.self) { line in
                            TerminalLine(text: line)
                        }
                    }
                }

                GlassGroup(spacing: 10) {
                    HStack(spacing: 10) {
                        GlassButton(
                            title: session.isPinned(command) ? "Pinned" : "Pin",
                            symbol: session.isPinned(command) ? "pin.fill" : "pin"
                        ) {
                            withAnimation(.bouncy) {
                                session.togglePin(command)
                            }
                        }
                        GlassButton(
                            title: copied ? "Copied" : "Copy",
                            symbol: copied ? "checkmark" : "doc.on.doc"
                        ) {
                            UIPasteboard.general.string = typed
                            withAnimation(.bouncy) {
                                copied = true
                            }
                        }
                    }
                }

                VStack(alignment: .leading, spacing: 14) {
                    Text("Good to know")
                        .font(.headline)
                    ForEach(command.notes, id: \.self) { note in
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Image(systemName: "circle.fill")
                                .font(.system(size: 6))
                                .opacity(0.8)
                            Text(note)
                                .font(.subheadline)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(18)
                .glass(cornerRadius: 28)
            }
            .padding(20)
            .foregroundStyle(.white)
        }
        .background(Sky())
        .navigationBarTitleDisplayMode(.inline)
    }
}
