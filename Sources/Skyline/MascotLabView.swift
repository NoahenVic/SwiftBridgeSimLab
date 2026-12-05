import SwiftUI

/// The third tab: the mascot, to play with.
struct MascotLabView: View {
    @State private var mascot = Mascot()
    @State private var clouds = true

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Terminal(title: "mascot") {
                        VStack(alignment: .leading, spacing: 8) {
                            MascotView(mascot: mascot, clouds: clouds)
                            TerminalLine(text: "› \(mascot.mood.title.lowercased())\(mascot.working ? ", working" : "")")
                        }
                    }

                    Text(mascot.mood.meaning)
                        .font(.subheadline)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .topLeading)

                    Text("Mood")
                        .font(.title3.bold())
                    GlassGroup(spacing: 10) {
                        HStack(spacing: 10) {
                            ForEach(Mood.allCases) { mood in
                                Button {
                                    mascot.feel(mood)
                                } label: {
                                    VStack(spacing: 8) {
                                        Circle()
                                            .fill(mood.accent)
                                            .frame(width: 22, height: 22)
                                            .overlay(
                                                Circle().strokeBorder(.white, lineWidth: mascot.mood == mood ? 3 : 0)
                                            )
                                        Text(mood.title)
                                            .font(.caption.weight(.semibold))
                                    }
                                    .frame(maxWidth: .infinity)
                                    .padding(.vertical, 12)
                                }
                                .buttonStyle(.plain)
                                .glass(cornerRadius: 20, interactive: true)
                            }
                        }
                    }

                    Text("Motion")
                        .font(.title3.bold())
                    VStack(spacing: 0) {
                        Toggle(isOn: $mascot.working) {
                            Label("Working", systemImage: "bolt.fill")
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                        Divider().overlay(.white.opacity(0.15)).padding(.leading, 52)
                        Toggle(isOn: $clouds) {
                            Label("Clouds", systemImage: "cloud.fill")
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                    }
                    .tint(Mood.success.accent)
                    .glass(cornerRadius: 26)

                    GlassGroup(spacing: 10) {
                        HStack(spacing: 10) {
                            GlassButton(title: "Fly in", symbol: "arrow.up.right") {
                                mascot.flyIn()
                            }
                            GlassButton(title: "Fly out", symbol: "wind") {
                                mascot.flyOut()
                            }
                        }
                    }

                    Text("It is the two contrails from SwiftBridge's icon. In the terminal it is drawn with braille characters, which is why it is made of dots here too.")
                        .font(.footnote)
                        .opacity(0.8)
                }
                .padding(.horizontal, 20)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .foregroundStyle(.white)
            }
            .background(Sky())
            .navigationTitle("Mascot")
        }
    }
}
