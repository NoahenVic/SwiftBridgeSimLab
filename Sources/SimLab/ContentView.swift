import SwiftUI

struct ContentView: View {
    @State private var taps = 0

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
                Image(systemName: "swift")
                    .font(.system(size: 72, weight: .bold))

                Text("SimLab")
                    .font(.largeTitle.bold())

                Text("Written on Windows.\nBuilt on a Mac in the cloud.")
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
