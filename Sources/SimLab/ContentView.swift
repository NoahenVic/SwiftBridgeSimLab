import SwiftUI

struct ContentView: View {
    @State private var color = Color.red
    @State private var text = ""
    @State private var moving = false
    @FocusState private var editing: Bool
    var body: some View {
        color.ignoresSafeArea()
            .contentShape(Rectangle())
            .overlay {
                GeometryReader { area in
                    let wide = area.size.width > area.size.height
                    Rectangle().fill(Color(red: wide ? 0 : 1, green: 1, blue: wide ? 1 : 0))
                        .frame(width: area.size.width * 0.22, height: area.size.height * 0.07)
                        .position(x: area.size.width * 0.5, y: area.size.height * 0.25)
                }
                .allowsHitTesting(false)
            }
            .overlay(alignment: .bottom) {
                Circle().fill(.white).frame(width: 24, height: 24)
                    .offset(x: moving ? 120 : -120, y: -50)
                    .allowsHitTesting(false)
                    .onAppear {
                        withAnimation(.linear(duration: 1).repeatForever()) { moving = true }
                    }
            }
            .onTapGesture { color = color == .green ? .red : .green }
            .simultaneousGesture(DragGesture().onEnded { _ in
                color = .blue
                editing = true
            })
            .overlay(alignment: .top) {
                TextField("SwiftBridge demo", text: $text)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .focused($editing)
                    .onChange(of: text) {
                        if text == "café België naïef 👋🏽 Azerty!? €@" { color = .red; editing = false }
                    }
                    .padding()
            }
    }
}
