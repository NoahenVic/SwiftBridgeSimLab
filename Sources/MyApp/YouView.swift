import SwiftUI

/// The fourth tab: who is signed in, a few switches, and the way out.
struct YouView: View {
    @EnvironmentObject private var session: Session
    @State private var asking = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 22) {
                    VStack(spacing: 10) {
                        Text(session.initials)
                            .font(.system(size: 34, weight: .bold, design: .rounded))
                            .frame(width: 96, height: 96)
                            .glass(cornerRadius: 48)
                        Text(session.name ?? "Guest")
                            .font(.title2.bold())
                        if !session.email.isEmpty {
                            Text(session.email)
                                .font(.subheadline)
                                .opacity(0.85)
                        }
                    }
                    .padding(.top, 12)

                    HStack(spacing: 12) {
                        figure(value: "\(session.builds.count)", label: "Builds")
                        figure(value: "\(session.succeededCount)", label: "Succeeded")
                        figure(value: "\(session.pinned.count)", label: "Pinned")
                    }

                    VStack(spacing: 0) {
                        Toggle(isOn: $session.notifications) {
                            Label("Tell me when a build ends", systemImage: "bell.badge.fill")
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                        line
                        Toggle(isOn: $session.sounds) {
                            Label("Sounds", systemImage: "speaker.wave.2.fill")
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                        line
                        Toggle(isOn: $session.weeklySummary) {
                            Label("Weekly summary", systemImage: "envelope.fill")
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                    }
                    .tint(Mood.success.accent)
                    .glass(cornerRadius: 26)

                    HStack(spacing: 14) {
                        AppMark(size: 56)
                        VStack(alignment: .leading, spacing: 4) {
                            Text("SwiftBridge")
                                .font(.headline)
                            Text("Builds iOS apps from Windows, on GitHub's macOS runners. Free and open source.")
                                .font(.footnote)
                                .opacity(0.88)
                                .fixedSize(horizontal: false, vertical: true)
                            if let address = URL(string: "https://github.com/NoahenVic/SwiftBridge") {
                                Link("github.com/NoahenVic/SwiftBridge", destination: address)
                                    .font(.footnote.weight(.semibold))
                                    .tint(.white)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                    .padding(16)
                    .glass(cornerRadius: 26)

                    Button(role: .destructive) {
                        asking = true
                    } label: {
                        Label("Sign out", systemImage: "rectangle.portrait.and.arrow.right")
                            .font(.headline)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 14)
                    }
                    .buttonStyle(.plain)
                    .glass(cornerRadius: 22, interactive: true)
                    // Asked at the button, so the question appears beside it.
                    .confirmationDialog("Sign out of this demo?", isPresented: $asking, titleVisibility: .visible) {
                        Button("Sign out", role: .destructive) {
                            withAnimation(.easeInOut(duration: 0.4)) {
                                session.signOut()
                            }
                        }
                        Button("Stay", role: .cancel) {}
                    }

                    Text("A demo app. Nothing you type leaves this phone.")
                        .font(.footnote)
                        .opacity(0.8)
                }
                .padding(.horizontal, 20)
                .padding(.bottom, 28)
                .foregroundStyle(.white)
            }
            .background(Sky())
            .navigationTitle("You")
        }
    }

    private var line: some View {
        Divider()
            .overlay(.white.opacity(0.15))
            .padding(.leading, 52)
    }

    private func figure(value: String, label: String) -> some View {
        VStack(spacing: 4) {
            Text(value)
                .font(.title2.bold())
                .monospacedDigit()
            Text(label)
                .font(.caption)
                .opacity(0.85)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 14)
        .glass(cornerRadius: 22)
    }
}
