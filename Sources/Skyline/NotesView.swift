import SwiftUI
import os

private let log = Logger(subsystem: "dev.swiftbridge.skyline", category: "notes")

/// One note. It has a name of its own, so two notes with the same words
/// stay two notes.
struct Note: Identifiable, Equatable {
    let id = UUID()
    let text: String
}

/// The fifth tab: notes, newest first. They live as long as the app runs.
struct NotesView: View {
    @State private var notes: [Note] = []
    @State private var draft = ""
    @FocusState private var typing: Bool

    /// What would be added: the draft without the blanks around it.
    private var trimmed: String {
        draft.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var count: String {
        switch notes.count {
        case 0: return "No notes so far"
        case 1: return "1 note"
        default: return "\(notes.count) notes"
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    HStack(spacing: 10) {
                        HStack(spacing: 12) {
                            Image(systemName: "square.and.pencil")
                                .frame(width: 22)
                                .opacity(0.8)
                            TextField("New note", text: $draft)
                                .focused($typing)
                                .submitLabel(.done)
                                .onSubmit(add)
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 13)
                        .background(.white.opacity(0.14), in: RoundedRectangle(cornerRadius: 16, style: .continuous))

                        Button(action: add) {
                            Text("Add")
                                .font(.headline)
                                .foregroundStyle(Color.ink)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 5)
                        }
                        .prominentButton()
                        .disabled(trimmed.isEmpty)
                    }
                    .padding(14)
                    .glass(cornerRadius: 28)

                    Text(count)
                        .font(.subheadline.weight(.semibold))
                        .monospacedDigit()
                        .opacity(0.9)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 6)

                    if !notes.isEmpty {
                        Button("Clear all") {
                            withAnimation(.snappy) {
                                notes.removeAll(keepingCapacity: true)
                            }
                        }
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity, alignment: .trailing)
                        .padding(.horizontal, 6)
                    }

                    if notes.isEmpty {
                        VStack(spacing: 10) {
                            Image(systemName: "note.text")
                                .font(.largeTitle)
                            Text("Nothing written down so far")
                                .font(.headline)
                            Text("Type a note and tap Add.")
                                .font(.subheadline)
                                .opacity(0.85)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.top, 60)
                    } else {
                        VStack(spacing: 12) {
                            ForEach(notes) { note in
                                NoteRow(note: note) {
                                    withAnimation(.snappy) {
                                        notes.removeAll { $0.id == note.id }
                                    }
                                }
                            }
                        }
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
                .foregroundStyle(.white)
            }
            .background(Sky())
            .navigationTitle("Notes")
        }
    }

    /// Puts the draft at the top of the list and empties the field.
    private func add() {
        let text = trimmed
        guard !text.isEmpty else { return }
        print("Notes: adding a note called", text)
        log.info("there were \(notes.count) notes before this one")
        withAnimation(.snappy) {
            notes.insert(Note(text: text), at: 0)
        }
        draft = ""
    }
}

/// One note in the list, with the button that removes it.
struct NoteRow: View {
    let note: Note
    let delete: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Text(note.text)
                .font(.body)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button(action: delete) {
                Image(systemName: "trash")
                    .font(.subheadline.weight(.semibold))
                    .frame(width: 40, height: 40)
                    .background(Color.terminal.opacity(0.75), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Delete \(note.text)")
        }
        .padding(.leading, 16)
        .padding(.trailing, 10)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .glass(cornerRadius: 24)
    }
}
