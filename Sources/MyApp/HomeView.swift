import SwiftUI

/// The first tab: a greeting, this week's progress, and places to go on with.
struct HomeView: View {
    @EnvironmentObject private var session: Session
    @State private var goal = 0.0

    private var greeting: String {
        switch Calendar.current.component(.hour, from: Date()) {
        case 5..<12: return "Good morning"
        case 12..<18: return "Good afternoon"
        default: return "Good evening"
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    header
                    week
                    tiles

                    Text("Pick up where you left off")
                        .font(.title3.bold())
                        .padding(.horizontal, 20)
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 14) {
                            ForEach(Place.all.prefix(4)) { place in
                                NavigationLink(value: place) {
                                    PlaceCard(place: place, favorite: session.isFavorite(place))
                                        .frame(width: 210, height: 150)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(.horizontal, 20)
                    }

                    Text("Recent")
                        .font(.title3.bold())
                        .padding(.horizontal, 20)
                    VStack(spacing: 0) {
                        ForEach(Activity.recent) { activity in
                            ActivityRow(activity: activity)
                            if activity.id != Activity.recent.last?.id {
                                Divider().overlay(.white.opacity(0.15)).padding(.leading, 62)
                            }
                        }
                    }
                    .glass(cornerRadius: 26)
                    .padding(.horizontal, 20)
                }
                .padding(.top, 8)
                .padding(.bottom, 28)
                .foregroundStyle(.white)
            }
            .background(Backdrop())
            .navigationDestination(for: Place.self) { place in
                PlaceDetail(place: place)
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        session.notifications.toggle()
                    } label: {
                        Image(systemName: session.notifications ? "bell.fill" : "bell.slash")
                    }
                }
            }
            .onAppear {
                goal = 0.72
            }
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(greeting)
                .font(.subheadline.weight(.semibold))
                .opacity(0.8)
            Text(session.name ?? "Guest")
                .font(.largeTitle.bold())
        }
        .padding(.horizontal, 20)
    }

    private var week: some View {
        HStack(spacing: 18) {
            ZStack {
                Circle()
                    .stroke(.white.opacity(0.2), lineWidth: 10)
                Circle()
                    .trim(from: 0, to: goal)
                    .stroke(.white, style: StrokeStyle(lineWidth: 10, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                    // Only the ring is animated. Animating the whole screen
                    // here would also move the glass while it first appears.
                    .animation(.easeOut(duration: 1.1), value: goal)
                Text("\(Int((goal * 100).rounded()))%")
                    .font(.headline)
                    .monospacedDigit()
            }
            .frame(width: 84, height: 84)

            VStack(alignment: .leading, spacing: 6) {
                Text("Your week")
                    .font(.headline)
                Text("Five of seven days done. Two more and the streak holds.")
                    .font(.subheadline)
                    .opacity(0.85)
            }
            Spacer(minLength: 0)
        }
        .padding(18)
        .glass(cornerRadius: 28)
        .padding(.horizontal, 20)
    }

    private var tiles: some View {
        GlassGroup(spacing: 12) {
            HStack(spacing: 12) {
                tile(symbol: "flame.fill", value: "12", label: "Day streak")
                tile(symbol: "heart.fill", value: "\(session.favorites.count)", label: "Liked")
                tile(symbol: "clock.fill", value: "3h 20m", label: "This week")
            }
        }
        .padding(.horizontal, 20)
    }

    private func tile(symbol: String, value: String, label: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Image(systemName: symbol)
                .font(.title3)
            Text(value)
                .font(.title3.bold())
                .monospacedDigit()
            Text(label)
                .font(.caption)
                .opacity(0.8)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .glass(cornerRadius: 22)
    }
}

/// One line of the list of recent things.
struct ActivityRow: View {
    let activity: Activity

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: activity.symbol)
                .font(.headline)
                .frame(width: 36, height: 36)
                .background(activity.color, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
            VStack(alignment: .leading, spacing: 2) {
                Text(activity.title)
                    .font(.subheadline.weight(.semibold))
                Text(activity.detail)
                    .font(.caption)
                    .opacity(0.8)
            }
            Spacer(minLength: 8)
            Text(activity.time)
                .font(.caption)
                .opacity(0.7)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
    }
}
