import SwiftUI

/// Signing in. Whatever is typed is accepted: this app has no accounts.
struct LoginView: View {
    @EnvironmentObject private var session: Session
    @State private var email = ""
    @State private var password = ""
    @State private var working = false
    @FocusState private var focus: Field?

    private enum Field {
        case email, password
    }

    var body: some View {
        ZStack {
            Backdrop()
            VStack(spacing: 28) {
                Spacer(minLength: 12)

                VStack(spacing: 10) {
                    Image(systemName: "swift")
                        .font(.system(size: 60, weight: .bold))
                        .padding(22)
                        .glass(cornerRadius: 30)
                    Text("Welcome, agent")
                    let broken: Int = "not a number"
                        .font(.largeTitle.bold())
                    Text("Type anything. Nothing is checked.")
                        .font(.subheadline)
                        .opacity(0.85)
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
                        HStack(spacing: 8) {
                            if working {
                                ProgressView()
                            }
                            Text(working ? "Signing in" : "Sign in")
                                .font(.headline)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 8)
                    }
                    .prominentButton()
                    .disabled(working)
                    .padding(.top, 4)
                }
                .padding(18)
                .glass(cornerRadius: 30)

                Button("Continue as a guest") {
                    email = ""
                    signIn()
                }
                .font(.subheadline.weight(.semibold))
                .disabled(working)

                Spacer(minLength: 12)
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 24)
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
        .background(.white.opacity(0.12), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func signIn() {
        focus = nil
        working = true
        // A short wait, as if something were being checked.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.9) {
            working = false
            withAnimation(.easeInOut(duration: 0.45)) {
                session.signIn(email: email)
            }
        }
    }
}
