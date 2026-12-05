import SwiftUI

/// The second tab: every place in a grid, with a search field.
struct ExploreView: View {
    @EnvironmentObject private var session: Session
    @State private var query = ""
    @State private var onlyLiked = false

    private var found: [Place] {
        Place.all.filter { place in
            let named = query.isEmpty
                || place.title.localizedCaseInsensitiveContains(query)
                || place.subtitle.localizedCaseInsensitiveContains(query)
            return named && (!onlyLiked || session.isFavorite(place))
        }
    }

    private let columns = [GridItem(.flexible(), spacing: 14), GridItem(.flexible(), spacing: 14)]

    var body: some View {
        NavigationStack {
            ScrollView {
                if found.isEmpty {
                    VStack(spacing: 10) {
                        Image(systemName: onlyLiked ? "heart.slash" : "magnifyingglass")
                            .font(.largeTitle)
                        Text(onlyLiked ? "Nothing liked yet" : "Nothing found")
                            .font(.headline)
                        Text(onlyLiked ? "Open a place and tap Like." : "Try another word.")
                            .font(.subheadline)
                            .opacity(0.8)
                    }
                    .foregroundStyle(.white)
                    .frame(maxWidth: .infinity)
                    .padding(.top, 80)
                } else {
                    LazyVGrid(columns: columns, spacing: 14) {
                        ForEach(found) { place in
                            NavigationLink(value: place) {
                                PlaceCard(place: place, favorite: session.isFavorite(place))
                                    .frame(height: 160)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.horizontal, 20)
                    .padding(.vertical, 12)
                }
            }
            .background(Backdrop(colors: Backdrop.night))
            .navigationTitle("Explore")
            .searchable(text: $query, prompt: "Places")
            .navigationDestination(for: Place.self) { place in
                PlaceDetail(place: place)
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        withAnimation(.snappy) {
                            onlyLiked.toggle()
                        }
                    } label: {
                        Image(systemName: onlyLiked ? "heart.fill" : "heart")
                    }
                }
            }
        }
    }
}

/// One place, opened.
struct PlaceDetail: View {
    let place: Place
    @EnvironmentObject private var session: Session
    @State private var saved = false
    @State private var progress = 0.35

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                ZStack {
                    place.gradient
                    Image(systemName: place.symbol)
                        .font(.system(size: 120, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.92))
                        .shadow(color: .black.opacity(0.2), radius: 18, y: 8)
                }
                .frame(height: 300)
                .clipShape(RoundedRectangle(cornerRadius: 34, style: .continuous))
                .overlay(alignment: .bottom) {
                    actions.padding(.bottom, 16)
                }

                VStack(alignment: .leading, spacing: 6) {
                    Text(place.title)
                        .font(.largeTitle.bold())
                    Text(place.subtitle)
                        .font(.title3)
                        .opacity(0.8)
                }

                Text(place.about)
                    .font(.body)
                    .opacity(0.92)

                VStack(alignment: .leading, spacing: 12) {
                    HStack {
                        Label("\(place.minutes) minutes", systemImage: "clock.fill")
                        Spacer()
                        Text("\(Int((progress * 100).rounded()))% done")
                            .monospacedDigit()
                            .opacity(0.8)
                    }
                    .font(.subheadline.weight(.semibold))
                    Slider(value: $progress)
                    Button {
                        withAnimation(.snappy) {
                            progress = progress >= 1 ? 0 : min(1, progress + 0.25)
                        }
                    } label: {
                        Text(progress >= 1 ? "Start again" : "Continue")
                            .font(.headline)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 6)
                    }
                    .prominentButton()
                }
                .padding(18)
                .glass(cornerRadius: 28)
            }
            .padding(20)
            .foregroundStyle(.white)
        }
        // Darker than the picture at the top, so that the picture stands out.
        .background(Backdrop(colors: [
            place.bottom,
            Color(red: 0.07, green: 0.08, blue: 0.18),
            Color(red: 0.04, green: 0.05, blue: 0.12),
        ]))
        .navigationBarTitleDisplayMode(.inline)
    }

    private var actions: some View {
        GlassGroup(spacing: 10) {
            HStack(spacing: 10) {
                GlassButton(
                    title: session.isFavorite(place) ? "Liked" : "Like",
                    symbol: session.isFavorite(place) ? "heart.fill" : "heart"
                ) {
                    withAnimation(.bouncy) {
                        session.toggleFavorite(place)
                    }
                }
                GlassButton(title: saved ? "Saved" : "Save", symbol: saved ? "bookmark.fill" : "bookmark") {
                    withAnimation(.bouncy) {
                        saved.toggle()
                    }
                }
            }
        }
    }
}
