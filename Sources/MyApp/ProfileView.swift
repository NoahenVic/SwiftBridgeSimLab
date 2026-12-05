import SwiftUI

/// The third tab: who is signed in, a few switches, and the way out.
struct ProfileView: View {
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
                        Text(session.email)
                            .font(.subheadline)
                            .opacity(0.8)
                    }
                    .padding(.top, 12)

                    HStack(spacing: 12) {
                        figure(value: "\(session.favorites.count)", label: "Liked")
                        figure(value: "12", label: "Day streak")
                        figure(value: "\(Place.all.count)", label: "Places")
                    }

                    VStack(spacing: 0) {
                        Toggle(isOn: $session.notifications) {
                            Label("Notifications", systemImage: "bell.badge.fill")
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                        line
                        Toggle(isOn: $session.haptics) {
                            Label("Haptics", systemImage: "hand.tap.fill")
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
                        .opacity(0.7)
                }
                .padding(.horizontal, 20)
                .padding(.bottom, 28)
                .foregroundStyle(.white)
            }
            .background(Backdrop(colors: Backdrop.night))
            .navigationTitle("Profile")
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
                .opacity(0.8)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 14)
        .glass(cornerRadius: 22)
    }
}
