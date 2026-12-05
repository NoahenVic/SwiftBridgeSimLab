import SwiftUI

/// What the mascot is feeling, which sets its colours and how it behaves.
/// These are the four moods it has in the terminal.
enum Mood: String, CaseIterable, Identifiable {
    case calm, waiting, success, failure

    var id: String { rawValue }

    var title: String {
        switch self {
        case .calm: return "Calm"
        case .waiting: return "Waiting"
        case .success: return "Success"
        case .failure: return "Failure"
        }
    }

    /// When the terminal shows this mood.
    var meaning: String {
        switch self {
        case .calm: return "Nothing special is happening, or a Mac is at work on your build."
        case .waiting: return "Waiting on something slow, such as a Mac in GitHub's queue."
        case .success: return "Something worked. The trail turns green and its tip sparkles."
        case .failure: return "Something failed. The trail turns red and sags, with pieces missing."
        }
    }

    /// Trail colours from its oldest part to its newest.
    var palette: [Tint] {
        switch self {
        case .calm: return [Tint(0, 110, 240), Tint(38, 170, 255), Tint(150, 215, 255), .white]
        case .waiting: return [Tint(176, 104, 0), Tint(240, 168, 36), Tint(255, 216, 128), .white]
        case .success: return [Tint(0, 138, 72), Tint(44, 204, 112), Tint(158, 240, 186), .white]
        case .failure: return [Tint(150, 22, 34), Tint(232, 54, 54), Tint(255, 128, 108), Tint(255, 208, 198)]
        }
    }

    /// The mood's main colour, for text shown beside the mascot.
    var accent: Color { palette[1].color }
}

/// A colour as red, green and blue from 0 to 255, so that two can be mixed.
struct Tint: Equatable {
    var red: Double
    var green: Double
    var blue: Double

    init(_ red: Double, _ green: Double, _ blue: Double) {
        self.red = red
        self.green = green
        self.blue = blue
    }

    static let white = Tint(255, 255, 255)
    /// What a collapsing trail darkens towards.
    static let ember = Tint(70, 14, 20)
    static let cloud = Tint(84, 104, 132)

    func mixed(with other: Tint, _ amount: Double) -> Tint {
        let amount = min(max(amount, 0), 1)
        return Tint(
            red + (other.red - red) * amount,
            green + (other.green - green) * amount,
            blue + (other.blue - blue) * amount
        )
    }

    var color: Color { Color(red: red / 255, green: green / 255, blue: blue / 255) }
}

/// The SwiftBridge mascot: the two contrails from the icon.
///
/// This holds what the mascot is doing. Its picture at any moment follows
/// from that and the time, so nothing has to be updated frame by frame:
/// change the mood and the colours fade across, a red trail picks itself
/// up, a green one sparkles.
struct Mascot: Equatable {
    private(set) var mood: Mood
    /// The mood before this one, which the colours fade from.
    private(set) var before: Mood
    private(set) var changed = Date.distantPast
    private(set) var arrived = Date()
    private(set) var left: Date?
    /// While it works, light keeps running up the trail.
    var working = false

    init(_ mood: Mood = .calm, working: Bool = false) {
        self.mood = mood
        self.before = mood
        self.working = working
    }

    mutating func feel(_ mood: Mood) {
        guard mood != self.mood else { return }
        before = self.mood
        self.mood = mood
        changed = Date()
    }

    /// Draws the trail again from its tails to its tip.
    mutating func flyIn() {
        arrived = Date()
        left = nil
    }

    /// Lets the trail fade away from its tails.
    mutating func flyOut() {
        left = Date()
    }

    var isGone: Bool { left != nil }

    /// Slow start, slow finish.
    fileprivate static func ease(_ t: Double) -> Double {
        let t = min(max(t, 0), 1)
        return t * t * t * (t * (t * 6 - 15) + 10)
    }

    fileprivate func pose(at now: Date) -> Pose {
        var pose = Pose()
        let clock = now.timeIntervalSinceReferenceDate
        pose.progress = Mascot.ease(now.timeIntervalSince(arrived) / 2.0)
        if let left {
            pose.start = Mascot.ease(now.timeIntervalSince(left) / 1.1)
        }

        // The colours start to turn a moment before the shape reacts.
        let since = now.timeIntervalSince(changed)
        if mood == .failure {
            pose.droop = Mascot.ease((since - 0.2) / 1.3)
        } else if before == .failure {
            pose.droop = 1 - Mascot.ease(since / 0.8)
        }
        if mood == .success, since > 0.2, since < 3.2 {
            pose.sparkle = (since - 0.2) / 1.5
        }

        if pose.progress < 1 {
            // The newest part glows while the trail is being drawn.
            pose.glow = pose.progress
        } else if working {
            pose.flow = (clock / 1.3).truncatingRemainder(dividingBy: 1)
        } else if let turn = Mascot.shimmer(at: now) {
            // At rest, a highlight runs up the trail every few seconds.
            pose.glow = -0.2 + 1.4 * turn
        }
        // A slow breath lifts and lowers the tip by a dot.
        pose.bob = pose.droop > 0 ? 0 : sin(clock * 2 * .pi / 4)
        return pose
    }

    /// How far the resting highlight has run up the trail (0 to 1), or
    /// nothing between runs. A run starts on a half second, which is when
    /// the picture is looked at while the mascot rests.
    fileprivate static func shimmer(at now: Date) -> Double? {
        let turn = now.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 6.5)
        return turn < 1.5 ? turn / 1.5 : nil
    }

    /// Whether the picture is changing quickly right now. A resting mascot
    /// only breathes and watches the clouds go by.
    fileprivate func isLively(at now: Date) -> Bool {
        if now.timeIntervalSince(arrived) < 2.2 { return true }
        if let left { return now.timeIntervalSince(left) < 1.3 }
        return working
            || now.timeIntervalSince(changed) < 3.6
            || Mascot.shimmer(at: now) != nil
    }

    /// The colours on screen now, which chase the mood's own.
    fileprivate func colours(at now: Date) -> [Tint] {
        let share = 1 - exp(-max(now.timeIntervalSince(changed), 0) / 0.22)
        return zip(before.palette, mood.palette).map { $0.mixed(with: $1, share) }
    }
}

/// How the mascot is drawn at one moment.
private struct Pose {
    /// The trail is drawn from `start` to `progress` of its length.
    var start = 0.0
    var progress = 1.0
    /// Where along the trail a single white highlight sits.
    var glow: Double?
    /// Phase of the highlights that keep running up the trail.
    var flow: Double?
    /// 0 intact, 1 sagging with pieces missing.
    var droop = 0.0
    /// Phase of the sparkles round the tip.
    var sparkle: Double?
    /// -1 to 1: lifts or lowers the tip by a dot.
    var bob = 0.0
}

/// The mascot, drawn in dots as it is in the terminal, where every character
/// is a small grid of braille dots.
struct MascotView: View {
    var mascot: Mascot
    var clouds = true

    var body: some View {
        // The picture is drawn often only while it changes quickly. At rest
        // it is drawn twice a second, on the half second, which keeps the
        // app light on a simulator that has no graphics card to draw with.
        TimelineView(.periodic(from: Date(timeIntervalSinceReferenceDate: 0), by: 0.5)) { tick in
            if mascot.isLively(at: tick.date) {
                TimelineView(.animation(minimumInterval: 1.0 / 15.0)) { frame in
                    picture(at: frame.date)
                }
            } else {
                picture(at: tick.date)
            }
        }
        .aspectRatio(CGFloat(Painter.across) / CGFloat(Painter.down), contentMode: .fit)
        .accessibilityLabel("The SwiftBridge mascot, \(mascot.mood.title.lowercased())")
    }

    private func picture(at now: Date) -> some View {
        Canvas { context, size in
            Painter(mascot: mascot, clouds: clouds).paint(&context, size: size, now: now)
        }
    }
}

private struct Painter {
    /// The size of the picture in dots: 18 by 5 terminal characters.
    static let across = 36
    static let down = 20

    let mascot: Mascot
    let clouds: Bool

    /// One curve of the mascot. `from` to `to` is the share of the whole
    /// trail it covers.
    struct Stroke {
        let curve: [(Double, Double)]
        let from: Double
        let to: Double
    }

    /// Two tails that start bottom-left and merge, then one trail that climbs
    /// and hooks back at the top, as in the icon.
    static let strokes = [
        Stroke(curve: [(0.02, 0.68), (0.30, 0.56), (0.55, 0.46), (0.72, 0.33)], from: 0, to: 0.6),
        Stroke(curve: [(0.20, 0.98), (0.34, 0.74), (0.50, 0.50), (0.72, 0.33)], from: 0, to: 0.6),
        Stroke(curve: [(0.72, 0.33), (0.88, 0.21), (0.99, 0.02), (0.68, 0.03)], from: 0.6, to: 1),
    ]

    /// Places round the tip where sparkles appear, with a phase offset each.
    static let sparkles: [(Int, Int, Double)] = [(17, 0, 0.0), (10, 0, 0.3), (17, 2, 0.55), (8, 1, 0.8)]

    /// A cloud that drifts behind the mascot: its shape in dots, the row of
    /// its top, its speed in dots a second, and where in its lane it starts.
    struct Cloud {
        let shape: [String]
        let top: Int
        let speed: Double
        let offset: Double
    }

    static let cloudShapes = [
        Cloud(shape: ["..####...", ".#######.", "#########"], top: 0, speed: 1.5, offset: 6),
        Cloud(shape: [".###.", "#####"], top: 16, speed: 2.6, offset: 24),
        Cloud(shape: ["..###..", "#######"], top: 8, speed: 0.9, offset: 40),
    ]

    static func bezier(_ curve: [(Double, Double)], _ t: Double) -> (Double, Double) {
        let u = 1 - t
        let weights = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t]
        var point = (0.0, 0.0)
        for (weight, corner) in zip(weights, curve) {
            point.0 += weight * corner.0
            point.1 += weight * corner.1
        }
        return point
    }

    /// A palette's colour at a point along the trail (0 tail, 1 tip).
    static func gradient(_ palette: [Tint], _ along: Double) -> Tint {
        let scaled = min(max(along, 0), 1) * Double(palette.count - 1)
        let index = min(Int(scaled), palette.count - 2)
        return palette[index].mixed(with: palette[index + 1], scaled - Double(index))
    }

    func paint(_ context: inout GraphicsContext, size: CGSize, now: Date) {
        let pose = mascot.pose(at: now)
        let palette = mascot.colours(at: now)
        let clock = now.timeIntervalSinceReferenceDate

        // Each lit dot remembers how far along the trail it is.
        var trail = [Double?](repeating: nil, count: Self.across * Self.down)
        func light(_ x: Int, _ y: Int, _ along: Double) {
            guard x >= 0, y >= 0, x < Self.across, y < Self.down else { return }
            let index = y * Self.across + x
            trail[index] = max(trail[index] ?? along, along)
        }

        let steps = 160
        let farX = Double(Self.across - 1)
        let farY = Double(Self.down - 1)
        for stroke in Self.strokes {
            let span = stroke.to - stroke.from
            let first = min(max((pose.start - stroke.from) / span, 0), 1)
            let last = min(max((pose.progress - stroke.from) / span, 0), 1)
            if last <= first { continue }
            for step in Int(Double(steps) * first)...Int(Double(steps) * last) {
                let t = Double(step) / Double(steps)
                let point = Self.bezier(stroke.curve, t)
                let along = stroke.from + span * t
                let x = Int((point.0 * farX).rounded())
                let y = Int((point.1 * farY).rounded())

                if pose.droop > 0 {
                    // A fixed scatter for each dot, so the same dots drop out
                    // in every frame, and more of them towards the tip.
                    let scatter = (x &* 73_856_093) ^ (y &* 19_349_663)
                    let chance = Double(((scatter % 100) + 100) % 100) / 100
                    if chance < pose.droop * (0.12 + 0.5 * along) { continue }
                }
                // Sagging and breathing move the tip most, the tails not at all.
                let lift = along * along
                let shift = Int((pose.droop * lift * 7 + pose.bob * lift).rounded())
                light(x, y + shift, along)
                // The tails are wide and the trail thins out towards its tip.
                if along < 0.4 {
                    light(x, y + shift + 1, along)
                }
            }
        }

        let pitch = size.width / CGFloat(Self.across)
        let radius = pitch * 0.38
        func dot(_ x: Int, _ y: Int) -> Path {
            Path(ellipseIn: CGRect(
                x: (CGFloat(x) + 0.5) * pitch - radius,
                y: (CGFloat(y) + 0.5) * pitch - radius,
                width: radius * 2,
                height: radius * 2
            ))
        }

        if clouds {
            // Clouds only show where the trail leaves room.
            let tint = Tint.cloud.mixed(with: palette[1], 0.2).color
            for (x, y) in cloudDots(at: clock) {
                guard x >= 0, y >= 0, x < Self.across, y < Self.down else { continue }
                if trail[y * Self.across + x] == nil {
                    context.fill(dot(x, y), with: .color(tint))
                }
            }
        }

        for y in 0..<Self.down {
            for x in 0..<Self.across {
                guard let along = trail[y * Self.across + x] else { continue }
                var shine = 0.0
                if let glow = pose.glow {
                    shine = max(shine, 1 - abs(glow - along) / 0.16)
                }
                if let phase = pose.flow {
                    // Bands of light half a trail apart, moving to the tip.
                    let wave = max(cos(2 * .pi * (along / 0.5 - phase)), 0)
                    shine = max(shine, wave * wave * wave * 0.75)
                }
                let colour = Self.gradient(palette, along)
                    .mixed(with: .white, shine)
                    .mixed(with: .ember, pose.droop * 0.5)
                context.fill(dot(x, y), with: .color(colour.color))
            }
        }

        if let phase = pose.sparkle {
            let sizes: [CGFloat] = [0, 0.35, 0.7, 1, 0.7, 0.35]
            for (column, row, offset) in Self.sparkles {
                let turn = (phase * 2 + offset).truncatingRemainder(dividingBy: 1)
                let scale = sizes[Int(turn * 6) % 6]
                if scale == 0 { continue }
                let centre = CGPoint(
                    x: (CGFloat(column) * 2 + 1) * pitch,
                    y: (CGFloat(row) * 4 + 2) * pitch
                )
                let reach = pitch * 1.8 * scale
                var star = Path()
                star.move(to: CGPoint(x: centre.x, y: centre.y - reach))
                star.addQuadCurve(to: CGPoint(x: centre.x + reach, y: centre.y), control: centre)
                star.addQuadCurve(to: CGPoint(x: centre.x, y: centre.y + reach), control: centre)
                star.addQuadCurve(to: CGPoint(x: centre.x - reach, y: centre.y), control: centre)
                star.addQuadCurve(to: CGPoint(x: centre.x, y: centre.y - reach), control: centre)
                star.closeSubpath()
                context.fill(star, with: .color(scale == 1 ? .white : palette[2].color))
            }
        }
    }

    /// Where the clouds' dots are after `seconds`. Each cloud crosses from
    /// right to left, then stays out of sight for a while.
    private func cloudDots(at seconds: Double) -> [(Int, Int)] {
        var dots: [(Int, Int)] = []
        let width = Double(Self.across)
        for cloud in Self.cloudShapes {
            let lane = width + Double(cloud.shape[0].count) + 12
            let travelled = (seconds * cloud.speed + cloud.offset).truncatingRemainder(dividingBy: lane)
            let left = Int((width - travelled).rounded())
            for (dy, row) in cloud.shape.enumerated() {
                for (dx, mark) in row.enumerated() where mark == "#" {
                    dots.append((left + dx, cloud.top + dy))
                }
            }
        }
        return dots
    }
}
