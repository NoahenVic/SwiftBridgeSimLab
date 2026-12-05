import SwiftUI

struct ContentView: View {
    @State private var taps = 0

    var body: some View {
        ZStack {
            LinearGradient(
                colors: [
                    Color(red: 0.05, green: 0.45, blue: 0.95),
                    Color(red: 0.10, green: 0.80, blue: 0.70),
                ],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
            .ignoresSafeArea()

            VStack(spacing: 24) {
                Image(systemName: "swift")
                    .font(.system(size: 72, weight: .bold))

                Text("MyApp")
                    .font(.largeTitle.bold())

                Text("Changed on Windows.\nRebuilt while you watch.")
                    .font(.title3)
                    .multilineTextAlignment(.center)
                    .opacity(0.9)

                Button {
                    taps += 1
                } label: {
                    Text(taps == 0 ? "Tap me" : "Tapped \(taps) times")
                        .font(.headline)
                        .padding(.horizontal, 28)
                        .padding(.vertical, 14)
                        .background(.white.opacity(0.2), in: Capsule())
                }
            }
            .foregroundStyle(.white)
            .padding()
        }
    }
}
