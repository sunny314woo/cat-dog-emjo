import SwiftUI
import UIKit

private func worksText(_ key: String) -> String {
    NSLocalizedString(key, tableName: "Works", bundle: .main, comment: "")
}

private func savedCount(_ count: Int) -> String {
    String(format: worksText("savedCount"), locale: .current, count)
}

private enum WorksFilter: String, CaseIterable, Identifiable {
    case all, progress, locked, unlocked
    var id: Self { self }

    func includes(_ work: StudioWork) -> Bool {
        switch self {
        case .all: return true
        case .progress: return work.polling || work.state == "STYLE_READY"
        case .locked: return work.state == "READY" && work.unlocked != true
        case .unlocked: return work.state == "READY" && work.unlocked == true
        }
    }

    func includes(_ work: CachedStickerWork) -> Bool {
        switch self {
        case .all: return true
        case .progress: return false
        case .locked: return work.entries.count == 2
        case .unlocked: return work.entries.count == 9
        }
    }
}

struct StudioWorksView<CachedDestination: View>: View {
    @ObservedObject var model: StudioModel
    let snapshot: StickerSnapshot?
    let libraryError: String?
    let onCreate: () -> Void
    let onOpenWork: () -> Void
    @ViewBuilder let cachedDestination: (CachedStickerWork) -> CachedDestination

    @State private var filter: WorksFilter = .all
    @Environment(\.colorScheme) private var colorScheme

    private var selectedTextColor: Color { colorScheme == .dark ? .black : .white }

    private var saved: [CachedStickerWork] {
        snapshot?.works.filter { !$0.entries.isEmpty } ?? []
    }
    private var visibleWork: [StudioWork] { model.history.filter(filter.includes) }
    private var savedOnly: [CachedStickerWork] {
        let online = Set(model.history.map(\.id))
        return saved.filter { !online.contains($0.id) && filter.includes($0) }
    }
    private var showDraft: Bool {
        model.pending != nil && model.account?.email != nil && (filter == .all || filter == .progress)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    filters
                    if let libraryError {
                        Label(libraryError, systemImage: "exclamationmark.circle")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    if let failure = model.failure {
                        HStack {
                            Text(failure).font(.footnote)
                            Spacer()
                            Button(worksText("retry")) { Task { await model.refresh() } }
                                .disabled(model.busy)
                        }.foregroundStyle(.secondary)
                    }
                    if showDraft {
                        Button(action: onCreate) {
                            Label(worksText("pendingUpload"), systemImage: "arrow.up.doc")
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .buttonStyle(.bordered).disabled(model.busy).accessibilityIdentifier("works-draft")
                    }
                    ForEach(visibleWork) { work in
                        remoteCard(work)
                    }
                    ForEach(savedOnly) { local in
                        NavigationLink { cachedDestination(local) } label: {
                            card {
                                row(title: local.id == "sample" ? worksText("sample") : workTitle(local.id),
                                    detail: savedCount(local.entries.count), systemImage: "arrow.down.circle",
                                    remote: nil, local: local)
                            }
                        }
                        .buttonStyle(.plain).accessibilityIdentifier("works-offline-" + local.id)
                    }
                    if visibleWork.isEmpty && savedOnly.isEmpty && !showDraft {
                        if model.busy {
                            ProgressView().frame(maxWidth: .infinity).padding(.vertical, 44)
                        } else {
                            emptyState
                        }
                    }
                    if model.historyCursor != nil {
                        Button(worksText("more")) { Task { await model.moreHistory() } }
                            .frame(maxWidth: .infinity).padding(.vertical, 8)
                            .disabled(model.busy).accessibilityIdentifier("works-more")
                    }
                }
                .padding(.horizontal, 20).padding(.bottom, 32).frame(maxWidth: 680)
                .frame(maxWidth: .infinity)
            }
            .background(StudioTheme.canvas)
            .navigationTitle(worksText("title"))
            .refreshable { await model.refresh() }
            .task { if !model.busy { await model.refresh() } }
        }
        .id(saved.map(\.revision))
    }

    private var filters: some View {
        ScrollView(.horizontal) {
            HStack(spacing: 7) {
                ForEach(WorksFilter.allCases) { option in
                    let active = option == filter
                    Button {
                        filter = option
                    } label: {
                        Text(worksText("filter." + option.rawValue))
                            .font(.subheadline.weight(.semibold))
                            .padding(.horizontal, 13).padding(.vertical, 8)
                            .foregroundStyle(active ? selectedTextColor : StudioTheme.ink)
                            .background(active ? StudioTheme.accent : StudioTheme.card, in: Capsule())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(active ? .isSelected : [])
                    .accessibilityIdentifier("works-filter-" + option.rawValue)
                }
            }.padding(.vertical, 7)
        }
        .scrollIndicators(.hidden)
    }

    private func remoteCard(_ work: StudioWork) -> some View {
        // A fresh server response can narrow permissions before the next disk reconciliation.
        let local = saved.first { item in
            item.id == work.id && Set(item.entries.map(\.cell)).isSubset(of: Set(work.allowed))
        }
        return card {
            Button {
                Task {
                    await model.open(work.id)
                    if model.work?.id == work.id && model.failure == nil { onOpenWork() }
                }
            } label: {
                row(title: work.title, detail: status(work), systemImage: symbol(work),
                    remote: work, local: local)
            }
            .buttonStyle(.plain).disabled(model.busy)
            .accessibilityIdentifier("works-open-" + work.id)
            if let local {
                Divider()
                NavigationLink { cachedDestination(local) } label: {
                    HStack(spacing: 8) {
                        Image(systemName: "arrow.down.circle")
                        Text(savedCount(local.entries.count))
                        Spacer()
                        Image(systemName: "chevron.right").font(.caption2)
                    }
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(.secondary).padding(.horizontal, 14).padding(.vertical, 10)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain).accessibilityIdentifier("works-offline-" + local.id)
            }
        }
    }

    private func status(_ work: StudioWork) -> String {
        guard work.state == "READY" else { return work.stateTitle }
        if work.unlocked == true { return worksText("nineUnlocked") }
        return work.allowed.count == 2 ? worksText("twoClaimed") : worksText("readyToUnlock")
    }

    private func symbol(_ work: StudioWork) -> String {
        if work.state == "STYLE_READY" { return "paintpalette" }
        if work.polling { return "clock" }
        if work.state == "READY" { return work.unlocked == true ? "lock.open" : "lock" }
        return "archivebox"
    }

    private func workTitle(_ id: String) -> String {
        String(format: worksText("workTitle"), locale: .current, String(id.prefix(8)))
    }

    private func card<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        VStack(spacing: 0, content: content)
            .background(StudioTheme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }

    private func row(title: String, detail: String, systemImage: String,
                     remote: StudioWork?, local: CachedStickerWork?) -> some View {
        HStack(spacing: 13) {
            WorksThumbnail(api: model.api, remote: remote, local: local, owner: snapshot?.account)
            VStack(alignment: .leading, spacing: 4) {
                Text(verbatim: title).font(.headline).foregroundStyle(StudioTheme.ink)
                Label(detail, systemImage: systemImage)
                    .font(.subheadline).foregroundStyle(.secondary)
                if let stamp = remote?.created {
                    Text(Date(timeIntervalSince1970: stamp), format: .dateTime.year().month().day().hour().minute())
                        .font(.caption).foregroundStyle(.secondary)
                }
            }.frame(maxWidth: .infinity, alignment: .leading)
            Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
        }
        .padding(12).contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var emptyState: some View {
        VStack(spacing: 12) {
            Image(systemName: "square.stack.3d.up")
                .font(.system(size: 36, weight: .medium)).foregroundStyle(StudioTheme.accent)
                .accessibilityHidden(true)
            Text(worksText("empty." + filter.rawValue)).font(.headline)
                .multilineTextAlignment(.center).foregroundStyle(StudioTheme.ink)
            if model.historyCursor == nil {
                Button(worksText("create"), action: onCreate)
                    .buttonStyle(.borderedProminent).accessibilityIdentifier("works-create")
            }
            if filter != .all {
                Button(worksText("showAll")) { filter = .all }.buttonStyle(.bordered)
            }
        }
        .padding(.vertical, 42).frame(maxWidth: .infinity)
    }
}

private struct WorksThumbnail: View {
    let api: StudioAPI
    let remote: StudioWork?
    let local: CachedStickerWork?
    let owner: String?
    @State private var image: UIImage?

    // The result preview is a protected JPEG. Original uploads and unrestricted PNGs
    // are never used for thumbnails in the history list.
    private var previewPath: [String]? {
        guard let remote else { return nil }
        switch remote.state {
        case "READY": return ["files", remote.id, "preview-1.jpg"]
        case "STYLE_READY", "QUEUED", "GENERATING", "PROCESSING": return ["style-previews", remote.id, "1"]
        default: return nil
        }
    }

    private var imageID: String {
        [owner, remote?.id, remote?.state, local?.revision.uuidString].compactMap { $0 }.joined(separator: "/")
    }

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(StudioTheme.accent.opacity(0.09))
            if let image {
                Image(uiImage: image).resizable().scaledToFit()
            } else {
                Image(systemName: remote?.polling == true ? "hourglass" : "rectangle.stack")
                    .font(.title3).foregroundStyle(StudioTheme.accent)
            }
        }
        .frame(width: 66, height: 66).clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .accessibilityHidden(true)
        .task(id: imageID) {
            image = nil
            if let local, let entry = local.entries.first,
               let url = try? StickerLibrary.shared().verifiedURL(for: entry, revision: local.revision),
               let decoded = UIImage(contentsOfFile: url.path) {
                image = decoded
            } else if let previewPath, let data = try? await api.bytes(previewPath), !Task.isCancelled {
                image = UIImage(data: data)
            }
        }
    }
}
