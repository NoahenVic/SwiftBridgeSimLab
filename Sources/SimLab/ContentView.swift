import SwiftUI

/// A test screen for the simulator viewer. Something on it always moves, so
/// frame rates can be measured, and it reports where each tap landed and what
/// was typed, so touches and the keyboard can be checked.
struct ContentView: View {
    @State private var taps = 0
    @State private var lastTap = "no tap yet"
    @State private var typed = ""
    @State private var presses = 0
    @FocusState private var typing: Bool

    var body: some View {
        ZStack {
            LinearGradient(
                colors: [
                    Color(red: 0.94, green: 0.32, blue: 0.22),
                    Color(red: 0.75, green: 0.35, blue: 0.95),
                ],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
            .ignoresSafeArea()

            VStack(spacing: 24) {
                TimelineView(.animation) { context in
                    let seconds = context.date.timeIntervalSinceReferenceDate
                    VStack(spacing: 12) {
                        Image(systemName: "swift")
                            .font(.system(size: 72, weight: .bold))
                            .rotationEffect(.degrees(seconds * 90))
                        Text(String(format: "%05.2f", seconds.truncatingRemainder(dividingBy: 60)))
                            .font(.title2.monospacedDigit())
                    }
                }

                Text("SimLab 19")
                    .font(.largeTitle.bold())

                Text("Written on Windows.\nBuilt on a Mac in the cloud.")
                    .font(.title3)
                    .multilineTextAlignment(.center)
                    .opacity(0.9)

                Text(taps == 0 ? "Tap anywhere" : "Tapped \(taps) times")
                    .font(.headline)
                    .padding(.horizontal, 28)
                    .padding(.vertical, 14)
                    .background(.white.opacity(0.2), in: Capsule())

                Text(lastTap)
                    .font(.footnote.monospaced())

                Button("Pressed \(presses) times") { presses += 1 }
                    .buttonStyle(.borderedProminent)
                    .tint(.white.opacity(0.3))

                TextField("Type here", text: $typed)
                    .focused($typing)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .padding(10)
                    .background(.white.opacity(0.2), in: RoundedRectangle(cornerRadius: 10))
                    .frame(maxWidth: 260)
            }
            .foregroundStyle(.white)
            .padding()
        }
        .contentShape(Rectangle())
        .onTapGesture(coordinateSpace: .global) { point in
            taps += 1
            lastTap = "tap at \(Int(point.x)), \(Int(point.y))"
        }
        .onAppear {
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { typing = true }
        }
    }
}
