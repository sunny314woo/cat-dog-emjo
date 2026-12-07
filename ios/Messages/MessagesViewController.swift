import Darwin
import Messages
import OSLog
import UIKit

final class MessagesViewController: MSMessagesAppViewController, MSStickerBrowserViewDataSource {
    private let browser = MSStickerBrowserView(frame: .zero, stickerSize: .regular)
    private let notice = UILabel()
    private let chooseWork = UIButton(type: .system)
    private var selectedID: String?
    private var observedRevision: UUID?
    private var items: [MSSticker] = []
    private var lastSize = CGSize.zero
    private var token: Int32 = 0
    private var observing = false

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        notice.font = .preferredFont(forTextStyle: .subheadline)
        notice.adjustsFontForContentSizeCategory = true
        notice.textColor = .secondaryLabel
        notice.textAlignment = .center
        notice.numberOfLines = 0
        chooseWork.setImage(UIImage(systemName: "square.grid.2x2"), for: .normal)
        chooseWork.accessibilityLabel = String(localized: "Choose a work")
        chooseWork.showsMenuAsPrimaryAction = true
        chooseWork.isHidden = true
        let heading = UIStackView(arrangedSubviews: [notice, chooseWork])
        heading.spacing = 8
        heading.translatesAutoresizingMaskIntoConstraints = false
        browser.translatesAutoresizingMaskIntoConstraints = false
        browser.dataSource = self
        view.addSubview(heading)
        view.addSubview(browser)
        let safe = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            heading.topAnchor.constraint(equalTo: safe.topAnchor, constant: 8),
            heading.leadingAnchor.constraint(equalTo: safe.leadingAnchor, constant: 12),
            heading.trailingAnchor.constraint(equalTo: safe.trailingAnchor, constant: -12),
            browser.topAnchor.constraint(equalTo: heading.bottomAnchor, constant: 4),
            browser.leadingAnchor.constraint(equalTo: safe.leadingAnchor),
            browser.trailingAnchor.constraint(equalTo: safe.trailingAnchor),
            browser.bottomAnchor.constraint(equalTo: view.bottomAnchor)
        ])
        notice.setContentCompressionResistancePriority(.required, for: .vertical)
        observing = notify_register_dispatch(StickerLibrary.changeNotification, &token, .main) { [weak self] _ in
            self?.reload()
        } == NOTIFY_STATUS_OK
        reload()
    }

    deinit { if observing { notify_cancel(token) } }

    override func willBecomeActive(with conversation: MSConversation) {
        super.willBecomeActive(with: conversation)
        loadViewIfNeeded()
        reload()
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        reload()
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        let size = browser.bounds.size
        guard size.width > 0, size.height > 0, size != lastSize else { return }
        lastSize = size
        browser.reloadData()
        #if DEBUG
        recordDrawerState()
        #endif
    }

    private func reload() {
        var loaded: [MSSticker] = []
        var message: String
        chooseWork.isHidden = true
        chooseWork.menu = nil
        do {
            let library = try StickerLibrary.shared()
            let state = try library.snapshot()
            var expected = 0
            if let state {
                if observedRevision != state.revision {
                    observedRevision = state.revision
                    selectedID = state.workID
                }
                let works = state.works
                let current = works.first(where: { $0.id == selectedID }) ?? works[0]
                expected = current.entries.count
                if works.count > 1 {
                    chooseWork.isHidden = false
                    chooseWork.menu = UIMenu(children: works.map { work in
                        let title = String(format: String(localized: "Work %@"), String(work.id.suffix(8)))
                        return UIAction(title: title, state: work.id == current.id ? .on : .off) { [weak self] _ in
                            self?.selectedID = work.id
                            self?.reload()
                        }
                    })
                }
                loaded = current.entries.compactMap { entry in
                    guard let url = library.verifiedURL(for: entry, revision: current.revision) else { return nil }
                    return try? MSSticker(contentsOfFileURL: url, localizedDescription: entry.localizedLabel)
                }
            }
            if loaded.count != expected {
                message = String(localized: "Open My Pet Stickers to repair missing stickers.")
            } else if loaded.isEmpty {
                message = String(localized: "Choose two stickers in My Pet Stickers to add them here.")
            } else {
                message = String(localized: "Tap a sticker to add it to your message.")
            }
        } catch {
            message = String(localized: "Open My Pet Stickers to sync the sticker library.")
        }
        notice.text = message
        items = loaded
        #if DEBUG
        requested.removeAll()
        #endif
        browser.reloadData()
        #if DEBUG
        recordDrawerState()
        #endif
    }

    func numberOfStickers(in stickerBrowserView: MSStickerBrowserView) -> Int { items.count }

    func stickerBrowserView(_ stickerBrowserView: MSStickerBrowserView, stickerAt index: Int) -> MSSticker {
        #if DEBUG
        requested.insert(index)
        recordDrawerState()
        #endif
        return items[index]
    }

    #if DEBUG
    // Only the latest on-device layout is kept. No message or sticker contents are recorded.
    private var requested = Set<Int>()
    private var lastReport: String?
    private let logger = Logger(subsystem: "uk.wisteriasoftware.emjo.prototype.MessagesExtension", category: "Drawer")

    private func recordDrawerState() {
        let size = browser.bounds.size
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
        let report = "build=\(build) items=\(items.count) requested=\(requested.count) bounds=\(Int(size.width))x\(Int(size.height)) attached=\(browser.window != nil)"
        guard report != lastReport else { return }
        lastReport = report
        logger.debug("\(report, privacy: .public)")
        guard let library = try? StickerLibrary.shared() else { return }
        try? Data(report.utf8).write(to: library.root.appendingPathComponent("drawer-debug.txt"), options: .atomic)
    }
    #endif
}
