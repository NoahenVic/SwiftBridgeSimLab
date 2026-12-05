import SwiftUI

/// Signing in. Whatever is typed is accepted: this app has no accounts.
struct WelcomeView: View {
    @EnvironmentObject private var session: Session
    @State private var email = ""
    @State private var password = ""
    @State private var working = false
    @State private var mascot = Mascot()
    @FocusState private var focus: Field?

    private enum Field {
        case email, password
    }

    private var status: String {
        if mascot.mood == .success { return "✓ Signed in" }
        return working ? "› Signing in" : "$ swiftbridge"
    }

    var body: some View {
        ZStack {
            Sky()
            ScrollView {
                VStack(spacing: 24) {
                    Terminal {
                        VStack(spacing: 10) {
                            MascotView(mascot: mascot)
                            TerminalLine(text: status)
                        }
                    }

                    HStack(spacing: 16) {
                        AppMark(size: 68)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("SwiftBridge")
                                .font(.largeTitle.bold())
                            Text("iOS apps, built from Windows.")
                                .font(.subheadline)
                                .opacity(0.9)
                        }
                        Spacer(minLength: 0)
                    }

                    VStack(spacing: 12) {
                        row(symbol: "envelope.fill") {
                            TextField("Email", text: $email)
                                .keyboardType(.emailAddress)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .focused($focus, equals: .email)
                                .submitLabel(.next)
                                .onSubmit { focus = .password }
                        }
                        row(symbol: "lock.fill") {
                            SecureField("Password", text: $password)
                                .focused($focus, equals: .password)
                                .submitLabel(.go)
                                .onSubmit(signIn)
                        }

                        Button(action: signIn) {
                            Text(working ? "Signing in" : "Sign in")
                                .font(.headline)
                                .foregroundStyle(Color.ink)
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 8)
                        }
                        .prominentButton()
                        .disabled(working)
                        .padding(.top, 4)

                        Text("Type anything at all. Nothing is checked.")
                            .font(.footnote)
                            .opacity(0.8)
                    }
                    .padding(18)
                    .glass(cornerRadius: 30)

                    Button("Continue as a guest") {
                        email = ""
                        signIn()
                    }
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.white)
                    .disabled(working)
                }
                .foregroundStyle(.white)
                .padding(.horizontal, 22)
                .padding(.vertical, 20)
            }
            .scrollBounceBehavior(.basedOnSize)
        }
    }

    private func row<Content: View>(symbol: String, @ViewBuilder content: () -> Content) -> some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .frame(width: 22)
                .opacity(0.8)
            content()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 13)
        .background(.white.opacity(0.14), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    /// The mascot waits, as it does for a Mac, then turns green.
    private func signIn() {
        guard !working else { return }
        focus = nil
        working = true
        mascot.working = true
        mascot.feel(.waiting)
        Task {
            try? await Task.sleep(for: .seconds(1.1))
            mascot.working = false
            mascot.feel(.success)
            try? await Task.sleep(for: .seconds(1.2))
            withAnimation(.easeInOut(duration: 0.45)) {
                session.signIn(email: email)
            }
        }
    }
}
