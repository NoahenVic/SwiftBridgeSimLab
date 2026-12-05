import SwiftUI

/// The sky from the SwiftBridge icon, behind every screen. Glass needs
/// something behind it to show: on flat black it would look like a grey box.
struct Sky: View {
    var body: some View {
        LinearGradient(
            colors: [
                Color(red: 0.00, green: 0.20, blue: 0.56),
                Color(red: 0.00, green: 0.41, blue: 0.90),
                Color(red: 0.16, green: 0.60, blue: 0.98),
            ],
            startPoint: .top,
            endPoint: .bottom
        )
        // Soft clouds, as in the icon. They lie over the sky and take no
        // room of their own: a cloud wider than the screen must not make
        // the screen wider.
        .overlay {
            ZStack {
                cloud(width: 460, height: 170, opacity: 0.30).offset(x: -120, y: -260)
                cloud(width: 400, height: 150, opacity: 0.22).offset(x: 150, y: 40)
                cloud(width: 540, height: 220, opacity: 0.34).offset(x: 30, y: 370)
            }
        }
        .clipped()
        .ignoresSafeArea()
    }

    /// A cloud as a gradient that fades out, not as a blurred shape: a blur
    /// is redrawn whenever something near it moves, and costs far more.
    private func cloud(width: CGFloat, height: CGFloat, opacity: Double) -> some View {
        Circle()
            .fill(RadialGradient(
                colors: [.white.opacity(opacity), .white.opacity(0)],
                center: .center,
                startRadius: 0,
                endRadius: width / 2
            ))
            .frame(width: width, height: width)
            .scaleEffect(x: 1, y: height / width)
    }
}

extension Color {
    /// The colour of a terminal window's background.
    static let terminal = Color(red: 0.035, green: 0.055, blue: 0.115)
    /// The deep blue of the top of the sky, for text on white.
    static let ink = Color(red: 0.00, green: 0.22, blue: 0.58)
}

extension View {
    /// Liquid Glass on iOS 26 and later, a blurred material before that.
    @ViewBuilder
    func glass(cornerRadius: CGFloat = 24, interactive: Bool = false) -> some View {
        if #available(iOS 26.0, *) {
            self.glassEffect(
                interactive ? Glass.regular.interactive() : Glass.regular,
                in: .rect(cornerRadius: cornerRadius)
            )
        } else {
            self.background(
                .ultraThinMaterial,
                in: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
            )
        }
    }

    /// The button that matters most on a screen: white, like the trails in
    /// the icon. Its label is drawn in `Color.ink`.
    @ViewBuilder
    func prominentButton() -> some View {
        if #available(iOS 26.0, *) {
            self.buttonStyle(.glassProminent).tint(.white)
        } else {
            self.buttonStyle(.borderedProminent).tint(.white)
        }
    }
}

/// Lets glass shapes that sit close together flow into one another on
/// iOS 26. Before that it is simply its content.
struct GlassGroup<Content: View>: View {
    var spacing: CGFloat = 12
    @ViewBuilder var content: () -> Content

    var body: some View {
        if #available(iOS 26.0, *) {
            GlassEffectContainer(spacing: spacing) { content() }
        } else {
            content()
        }
    }
}

/// A small glass button with a symbol and a word.
struct GlassButton: View {
    let title: String
    let symbol: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
                .font(.subheadline.weight(.semibold))
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
        }
        .buttonStyle(.plain)
        .glass(cornerRadius: 20, interactive: true)
    }
}

/// A terminal window: where SwiftBridge lives, and so where its mascot does.
struct Terminal<Content: View>: View {
    var title = "swiftbridge"
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ZStack {
                HStack(spacing: 7) {
                    Circle().fill(Color(red: 1.00, green: 0.37, blue: 0.34))
                    Circle().fill(Color(red: 1.00, green: 0.74, blue: 0.18))
                    Circle().fill(Color(red: 0.16, green: 0.79, blue: 0.25))
                    Spacer()
                }
                .frame(height: 11)
                Text(title)
                    .font(.caption.monospaced())
                    .foregroundStyle(.white.opacity(0.45))
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)

            content()
                .padding(.horizontal, 16)
                .padding(.bottom, 16)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            // The shadow belongs to the window's back alone. On the whole
            // window it would be worked out again for every frame of what
            // moves inside.
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .fill(Color.terminal)
                .shadow(color: .black.opacity(0.25), radius: 18, y: 10)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .strokeBorder(.white.opacity(0.14))
        )
    }
}

/// One line of a terminal: a prompt and what was typed, or what came back.
struct TerminalLine: View {
    let text: String

    private var isCommand: Bool { text.hasPrefix("$ ") }

    private var tone: Color {
        if isCommand { return .white }
        if text.hasPrefix("✓") { return Mood.success.accent }
        if text.hasPrefix("✗") { return Mood.failure.accent }
        if text.hasPrefix("›") { return Mood.calm.accent }
        return .white.opacity(0.6)
    }

    var body: some View {
        Text(text)
            .font(.footnote.monospaced())
            .fontWeight(isCommand ? .semibold : .regular)
            .foregroundStyle(tone)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The SwiftBridge icon.
struct AppMark: View {
    var size: CGFloat = 72

    var body: some View {
        Image("Icon")
            .resizable()
            .interpolation(.high)
            .frame(width: size, height: size)
            .clipShape(RoundedRectangle(cornerRadius: size * 0.225, style: .continuous))
            .shadow(color: .black.opacity(0.3), radius: size * 0.16, y: size * 0.08)
            .accessibilityLabel("SwiftBridge")
    }
}
