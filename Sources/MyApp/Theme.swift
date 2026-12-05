import SwiftUI

/// The coloured background behind every screen. Glass needs something
/// behind it to show: flat black would make it look like a grey box.
struct Backdrop: View {
    var colors: [Color] = Backdrop.dusk

    static let dusk = [
        Color(red: 0.93, green: 0.36, blue: 0.30),
        Color(red: 0.62, green: 0.26, blue: 0.80),
        Color(red: 0.16, green: 0.20, blue: 0.62),
    ]
    static let night = [
        Color(red: 0.20, green: 0.24, blue: 0.70),
        Color(red: 0.33, green: 0.16, blue: 0.55),
        Color(red: 0.06, green: 0.07, blue: 0.16),
    ]

    var body: some View {
        ZStack {
            LinearGradient(colors: colors, startPoint: .topLeading, endPoint: .bottomTrailing)
            Circle()
                .fill(Color.white.opacity(0.16))
                .frame(width: 280, height: 280)
                .blur(radius: 70)
                .offset(x: -130, y: -280)
            Circle()
                .fill(Color.orange.opacity(0.28))
                .frame(width: 240, height: 240)
                .blur(radius: 80)
                .offset(x: 150, y: 250)
        }
        .ignoresSafeArea()
    }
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

    /// The button that matters most on a screen.
    @ViewBuilder
    func prominentButton() -> some View {
        if #available(iOS 26.0, *) {
            self.buttonStyle(.glassProminent)
        } else {
            self.buttonStyle(.borderedProminent)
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

/// One of the built-in places, drawn as a coloured card.
struct PlaceCard: View {
    let place: Place
    var favorite = false

    var body: some View {
        ZStack(alignment: .bottomLeading) {
            place.gradient
            Image(systemName: place.symbol)
                .font(.system(size: 84, weight: .semibold))
                .foregroundStyle(.white.opacity(0.22))
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topTrailing)
                .padding(10)
            VStack(alignment: .leading, spacing: 2) {
                Text(place.title).font(.headline)
                Text(place.subtitle).font(.caption).opacity(0.85)
            }
            .padding(14)
            if favorite {
                Image(systemName: "heart.fill")
                    .font(.footnote.weight(.bold))
                    .padding(8)
                    .background(.black.opacity(0.25), in: Circle())
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                    .padding(10)
            }
        }
        .foregroundStyle(.white)
        .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
    }
}
