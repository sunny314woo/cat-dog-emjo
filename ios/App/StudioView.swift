import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

struct StudioView: View {
    @ObservedObject var model: StudioModel
    let cachedWork: CachedStickerWork?
    let activateCachedWork: (StudioWork) -> Bool
    let openWorks: () -> Void
    let openAccount: () -> Void
    @State private var photoItems: [PhotosPickerItem] = []
    @State private var reviewingPhotos = false
    @State private var showOptions = false
    @State private var accountPage: StudioAccountPage?
    @State private var confirmation: Confirmation?
    @State private var enlarged: StudioStyle?
    @State private var cropPhoto: StudioEditablePhoto?
    @State private var export: StudioExport?
    @State private var packExport: StudioPackExport?
    @State private var showPackExporter = false
    @State private var showExportFailure = false
    @State private var feedbackWork: StudioWork?
    @State private var showMessagesGuide = false
    @State private var showExample = false
    @State private var verifiedCopy: VerifiedCopy?

    private struct VerifiedCopy {
        let revision: UUID
        let images: [Int: UIImage]
        let labels: [Int: String]
    }

    private enum Confirmation: String, Identifiable {
        case claim, unlock, cancel
        var id: Self { self }
    }

    init(model: StudioModel, cachedWork: CachedStickerWork?, activateCachedWork: @escaping (StudioWork) -> Bool,
         openWorks: @escaping () -> Void, openAccount: @escaping () -> Void) {
        self.model = model
        self.cachedWork = cachedWork
        self.activateCachedWork = activateCachedWork
        self.openWorks = openWorks
        self.openAccount = openAccount
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 22) {
                        if model.api.base == nil {
                            exampleHeader
                            ContentUnavailableView {
                                Label(studioText("serviceDisconnected"), systemImage: "network.slash")
                            } description: { Text(studioText("noEndpoint")) }
                            .accessibilityIdentifier("studio-unconfigured")
                            StudioPrivacyLink()
                        } else if model.account?.email == nil {
                            exampleHeader
                            StudioSignInForm(model: model)
                        } else if let work = model.work {
                            workView(work)
                        } else {
                            maker
                        }
                        if model.busy { ProgressView().frame(maxWidth: .infinity) }
                        if let message = model.notice {
                            Label(message, systemImage: "checkmark.circle").foregroundStyle(.secondary)
                                .accessibilityIdentifier("studio-notice")
                        }
                        if let error = model.failure {
                            Label(error, systemImage: "exclamationmark.circle").foregroundStyle(.red)
                                .accessibilityIdentifier("studio-error")
                            Button(studioText("refresh")) { Task { await model.refresh() } }
                        }
                    }
                    .padding(20)
                    .id("studio-page-top")
                    .frame(maxWidth: 600, alignment: .leading)
                    .frame(maxWidth: .infinity)
                    .disabled(model.busy)
                }
                .onChange(of: reviewingPhotos) { _, _ in proxy.scrollTo("studio-page-top", anchor: .top) }
                .onChange(of: model.work?.state) { _, _ in proxy.scrollTo("studio-page-top", anchor: .top) }
                .onChange(of: model.work?.allowed) { _, _ in proxy.scrollTo("studio-page-top", anchor: .top) }
                .onChange(of: model.account?.email) { _, _ in proxy.scrollTo("studio-page-top", anchor: .top) }
                .safeAreaInset(edge: .bottom, spacing: 0) {
                    if let work = model.work, canClaim(work) { claimBar }
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .background(StudioTheme.canvas)
            .navigationTitle(createText("create"))
            .sheet(item: $accountPage) { start in
                StudioAccountCenter(model: model, start: start, openWork: { id in
                    accountPage = nil; Task { await model.open(id) }
                }, newWork: {
                    accountPage = nil; photoItems = []; model.showMaker()
                }, signOut: {
                    Task { await model.signOut() }
                })
            }
            .sheet(item: $enlarged) { style in
                if let work = model.work {
                    NavigationStack {
                        StudioImage(api: model.api, path: ["style-previews",work.id,String(style.index)],
                                    fullSize: true, label: style.title)
                            .padding().navigationTitle(style.title).navigationBarTitleDisplayMode(.inline)
                            .safeAreaInset(edge: .bottom) {
                                Button {
                                    model.selectedStyle = style.id
                                    enlarged = nil
                                } label: { Text(createText("useStyle")).frame(maxWidth: .infinity) }
                                    .buttonStyle(.borderedProminent).controlSize(.large).padding()
                                    .accessibilityIdentifier("studio-confirm-enlarged-style")
                            }
                            .toolbar { Button(studioText("done")) { enlarged = nil } }
                    }
                }
            }
            .sheet(item: $cropPhoto) { item in
                StudioCrop(photo: item.data) { data in
                    model.crop(item.id, to: data); cropPhoto = nil
                }
            }
            .sheet(item: $export) { file in StudioExportView(file: file) }
            .fileExporter(isPresented: $showPackExporter, document: packExport, contentType: .zip,
                          defaultFilename: packExport?.filename) { result in
                packExport = nil
                if case let .failure(error) = result, (error as NSError).code != NSUserCancelledError {
                    showExportFailure = true
                }
            }
            .alert(createText("packSaveFailed"), isPresented: $showExportFailure) {
                Button(studioText("done"), role: .cancel) {}
            }
            .sheet(item: $feedbackWork) { work in StudioFeedback(model: model, work: work) }
            .sheet(isPresented: $showMessagesGuide) { messagesGuide }
            .sheet(isPresented: $showExample) {
                NavigationStack {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 18) {
                            Text(createText("sampleDescribe")).foregroundStyle(.secondary)
                            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 3), spacing: 8) {
                                ForEach(1...9, id: \.self) { cell in
                                    if let url = try? SampleWork.imageURL(cell), let image = UIImage(contentsOfFile: url.path) {
                                        Image(uiImage: image).resizable().scaledToFit()
                                            .padding(4).background(StudioTheme.card, in: RoundedRectangle(cornerRadius: 14))
                                            .accessibilityLabel(Bundle.main.localizedString(forKey: StickerLibrary.labels[cell - 1], value: nil, table: nil))
                                            .accessibilityIdentifier("studio-example-cell-" + String(cell))
                                    }
                                }
                            }
                            Text(createText("firstTrialTerms")).font(.subheadline)
                        }.padding(20)
                    }.background(StudioTheme.canvas)
                    .navigationTitle(createText("sampleSetTitle")).navigationBarTitleDisplayMode(.inline)
                    .toolbar { Button(studioText("done")) { showExample = false } }
                }
            }
            .alert(item: $confirmation) { value in
                let (title, action): (String, () -> Void)
                switch value {
                case .claim: (title, action) = (studioText("confirmClaim"), { Task { await model.claim() } })
                case .unlock: (title, action) = (studioText("confirmUnlock"), { Task { await model.unlock() } })
                case .cancel: (title, action) = (studioText("confirmCancel"), { Task { await model.cancelPreview() } })
                }
                return Alert(title: Text(title), primaryButton: .default(Text(studioText("confirm")), action: action),
                             secondaryButton: .cancel(Text(studioText("back"))))
            }
            .task(id: cachedWork?.revision) { loadVerifiedCopy() }
            .onChange(of: model.work?.id) { _, _ in
                reviewingPhotos = false; showOptions = false; showMessagesGuide = false; export = nil
                packExport = nil; showPackExporter = false
            }
            .onChange(of: model.work?.allowed) { previous, current in
                if let previous, let current, !Set(previous).isSubset(of: Set(current)) {
                    export = nil
                    packExport = nil; showPackExporter = false
                    if current.isEmpty { showMessagesGuide = false }
                }
            }
            .onChange(of: model.images.isEmpty) { _, empty in if empty { reviewingPhotos = false } }
            .onChange(of: model.account?.email) { _, _ in
                photoItems = []; accountPage = nil; reviewingPhotos = false; showOptions = false; enlarged = nil
                cropPhoto = nil; export = nil; feedbackWork = nil; showMessagesGuide = false
                packExport = nil; showPackExporter = false
            }
        }
    }

    private var exampleHeader: some View {
        VStack(alignment: .leading, spacing: 14) {
            sampleCats(height: 88)
            Text(createText("exampleTitle")).font(.title2.weight(.bold))
            Text(studioText("twoStageGuide")).font(.subheadline).foregroundStyle(.secondary)
            Button { showExample = true } label: {
                Label(createText("seeSample"), systemImage: "square.grid.3x3")
            }.accessibilityIdentifier("studio-preview-example")
        }
        .padding(18).frame(maxWidth: .infinity, alignment: .leading)
        .background(StudioTheme.accent.opacity(0.10), in: RoundedRectangle(cornerRadius: 22))
    }

    private func sampleCats(height: CGFloat) -> some View {
        HStack(spacing: 4) {
            ForEach([1, 6, 8], id: \.self) { cell in
                if let url = Bundle.main.url(forResource: "cat-\(cell)", withExtension: "png", subdirectory: "DemoCat"),
                   let image = UIImage(contentsOfFile: url.path) {
                    Image(uiImage: image).resizable().scaledToFit()
                        .frame(maxWidth: .infinity).frame(height: height)
                }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(createText("catExample"))
    }

    private var photoPlaceholder: some View {
        let group = model.subject == "group"
        return VStack(spacing: 7) {
            if model.subject == "pet" {
                sampleCats(height: 106)
                Text(createText("catExample")).font(.footnote.weight(.medium))
            } else {
                Image(systemName: group ? "person.2.crop.square.stack" : "person.crop.square")
                    .font(.system(size: 52, weight: .light))
                    .accessibilityHidden(true)
                Text(createText(group ? "groupPlaceholder" : "personPlaceholder")).font(.footnote.weight(.medium))
            }
        }
        .foregroundStyle(StudioTheme.ink)
        .padding(10).frame(maxWidth: .infinity, minHeight: 144)
        .background(LinearGradient(colors: [StudioTheme.accent.opacity(0.14), .yellow.opacity(0.09)],
                                   startPoint: .topLeading, endPoint: .bottomTrailing),
                    in: RoundedRectangle(cornerRadius: 16))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(createText(group ? "groupPlaceholder" : model.subject == "pet" ? "catExample" : "personPlaceholder"))
        .accessibilityIdentifier("studio-photo-placeholder")
    }

    @ViewBuilder private var maker: some View {
        if let pending = model.pending {
            stepHeader(0, title: studioText("resumeUpload"), detail: studioFormat("pendingPhotos", pending.images.count))
            primary("resumeUpload", id: "studio-resume") { await model.begin() }
            Button(studioText("discardUpload"), role: .destructive) { Task { await model.discardDraft() } }
        } else if let current = model.history.first(where: { $0.polling || $0.state == "STYLE_READY" }) {
            let picking = current.state == "STYLE_READY"
            let stage = picking ? 1 : (current.state.hasPrefix("PREVIEW_") ? 0 : 2)
            stepHeader(stage, title: shellText("resumeWork"), detail: current.statusDescription)
            card {
                if picking {
                    HStack(spacing: 6) {
                        ForEach(1...4, id: \.self) { index in
                            StudioImage(api: model.api, path: ["style-previews", current.id, String(index)],
                                        label: studioFormat("styleNumber", index))
                                .aspectRatio(1, contentMode: .fit)
                        }
                    }
                }
                Button {
                    Task { await model.open(current.id) }
                } label: {
                    Text(shellText(picking ? "resumeStyles" : "resumeProgress")).frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent).controlSize(.large).accessibilityIdentifier("studio-resume-work")
            }
            Button(studioText("history"), action: openWorks)
        } else if let config = model.config, config.available {
            let hasCredit = model.account?.trialAvailable == true || (config.paidGenerationEnabled && (model.account?.packBalance ?? 0) > 0)
            let group = model.subject == "group"
            if reviewingPhotos && !model.images.isEmpty {
                stepHeader(0, title: createText("reviewTitle"), detail: nil)
                Button { reviewingPhotos = false } label: {
                    Label(createText("editPhotos"), systemImage: "chevron.backward")
                }.accessibilityIdentifier("studio-edit-photos")
                card {
                    photoStrip
                    DisclosureGroup(isExpanded: $showOptions) {
                        VStack(spacing: 14) {
                            Toggle(studioText("includeCaptions"), isOn: $model.options.captions)
                                .accessibilityIdentifier("studio-captions")
                            Toggle(studioText("includeAccessories"), isOn: $model.options.accessories)
                                .accessibilityIdentifier("studio-accessories")
                        }.padding(.top, 8)
                    } label: {
                        Label(createText("options"), systemImage: "slider.horizontal.3").font(.subheadline.weight(.medium))
                    }.accessibilityIdentifier("studio-options")
                }
                card {
                    Toggle(isOn: $model.consent) {
                        Text(config.aiProvider == "demo" ? studioText("demoConsent")
                             : studioFormat("providerConsent", studioText("provider." + config.aiProvider)))
                    }.accessibilityIdentifier("studio-consent")
                    if group { Text(createText("groupPermission")).font(.footnote) }
                    Text(config.aiProvider == "demo" ? studioText("demoConsentInfo") : createText("firstPhotoRights"))
                        .font(.footnote).foregroundStyle(.secondary)
                    StudioPrivacyLink().font(.footnote)
                    #if DEBUG
                    if config.aiProvider != "demo" && model.account?.demo == true {
                        Text(studioText("developerQuota")).font(.footnote).foregroundStyle(.secondary)
                    }
                    #endif
                }
                if hasCredit {
                    Label(createText(model.account?.trialAvailable == true ? "reviewFree" : "reviewPaid"),
                          systemImage: "square.stack").font(.subheadline.weight(.medium))
                        .accessibilityIdentifier("studio-creation-cost")
                }
                primary("createStyles", id: "studio-create") { await model.begin() }
                    .disabled(!model.consent || !config.subjectTypes.contains(model.subject) || config.imageGenerationReady == false || !hasCredit)
            } else {
                let hasPhotos = !model.images.isEmpty
                stepHeader(0, title: createText("photoTitle"),
                           detail: group ? createText("groupPhotoGuide") : model.subject == "pet" ? createText("animalPhotoGuide") : createText("portraitPhotoGuide"))
                card {
                    Picker(studioText("subject"), selection: $model.subject) {
                        if config.subjectTypes.contains("pet") { Text(createText("animal")).tag("pet") }
                        if config.subjectTypes.contains("human") { Text(studioText("human")).tag("human") }
                        if config.subjectTypes.contains("group") { Text(createText("group")).tag("group") }
                    }.pickerStyle(.segmented).accessibilityIdentifier("studio-subject")
                        .onChange(of: model.subject) { _, _ in
                            model.consent = false
                            if !photoItems.isEmpty { photoItems = [] }
                        }
                    if group {
                        Text(createText("groupSize")).font(.subheadline.weight(.medium))
                        Picker(createText("groupSize"), selection: $model.groupSize) {
                            ForEach(2...4, id: \.self) { Text(String($0)).tag($0) }
                        }.pickerStyle(.segmented).accessibilityIdentifier("studio-group-size")
                            .onChange(of: model.groupSize) { _, _ in model.consent = false }
                    }
                    if hasPhotos { photoStrip } else { photoPlaceholder }
                    PhotosPicker(selection: $photoItems, maxSelectionCount: group ? 1 : 3, selectionBehavior: .ordered, matching: .images) {
                        Label(studioText(hasPhotos ? "changePhotos" : "pickPhotos"), systemImage: "photo.badge.plus")
                            .font(.headline)
                            .foregroundStyle(hasPhotos ? StudioTheme.accent : Color(uiColor: .systemBackground))
                            .frame(maxWidth: .infinity, minHeight: 48)
                            .background(hasPhotos ? StudioTheme.accent.opacity(0.08) : StudioTheme.accent,
                                        in: RoundedRectangle(cornerRadius: 12))
                    }
                    .accessibilityIdentifier("studio-photos")
                    .onChange(of: photoItems) { _, items in Task { await model.loadPhotos(items) } }
                }
                if hasPhotos {
                    Button { reviewingPhotos = true } label: {
                        Text(createText("continuePhotos")).frame(maxWidth: .infinity)
                    }.buttonStyle(.borderedProminent).controlSize(.large)
                        .accessibilityIdentifier("studio-review-photos")
                }
            }
            if config.imageGenerationReady == false {
                Label(studioText("providerNotReady"), systemImage: "info.circle")
                    .font(.footnote).foregroundStyle(.secondary).accessibilityIdentifier("studio-provider-not-ready")
            }
            if !hasCredit {
                card {
                    Text(studioText("noCredit")).foregroundStyle(.secondary)
                    if config.simulatesOrders || config.usesStoreKit {
                        Button(config.usesStoreKit ? purchaseText("buySets") : studioText("testPurchase")) {
                            accountPage = .purchase(nil)
                        }.accessibilityIdentifier("studio-maker-buy")
                    } else {
                        Button(studioText("account"), action: openAccount)
                    }
                    Button(studioText("history"), action: openWorks)
                }
            }
        } else if model.busy {
            EmptyView()
        } else {
            Text(studioText("studioUnavailable")).foregroundStyle(.secondary)
            Button(studioText("refresh")) { Task { await model.refresh() } }
        }
    }

    private var photoStrip: some View {
        HStack(alignment: .top, spacing: 10) {
            ForEach(Array(model.images.enumerated()), id: \.offset) { index, bytes in
                if let image = UIImage(data: bytes) {
                    Menu {
                        if index > 0 { Button(studioText("makePrimary")) { model.makePrimary(index) } }
                        Button(studioText("crop")) {
                            if model.originals.indices.contains(index) {
                                cropPhoto = StudioEditablePhoto(id: index, data: model.originals[index])
                            }
                        }
                        Button(studioText("removePhoto"), role: .destructive) { model.removePhoto(index) }
                    } label: {
                        VStack(alignment: .leading, spacing: 5) {
                            Image(uiImage: image).resizable().scaledToFill().frame(width: 72, height: 72)
                                .clipShape(RoundedRectangle(cornerRadius: 10))
                                .overlay(alignment: .topTrailing) {
                                    Image(systemName: "ellipsis.circle.fill").symbolRenderingMode(.palette)
                                        .foregroundStyle(.white, .black.opacity(0.65)).padding(3)
                                }
                            if index == 0 { Text(createText("mainPhoto")).font(.caption2).foregroundStyle(.secondary) }
                        }
                    }.accessibilityLabel(studioFormat("editReference", index + 1))
                        .accessibilityIdentifier("studio-edit-photo-\(index + 1)")
                }
            }
        }
    }

    private func stepHeader(_ current: Int, title: String, detail: String?) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 8) {
                ForEach(Array(["photos", "styles", "stickers"].enumerated()), id: \.offset) { index, key in
                    VStack(alignment: .leading, spacing: 6) {
                        Capsule().fill(index <= current ? StudioTheme.accent : Color.secondary.opacity(0.20)).frame(height: 3)
                        Text(createText(key)).font(.caption.weight(index == current ? .bold : .regular))
                            .foregroundStyle(index == current ? StudioTheme.ink : .secondary)
                    }
                }
            }.accessibilityElement(children: .ignore)
                .accessibilityLabel(String(format: createText("stepFormat"), current + 1, createText(["photos","styles","stickers"][current])))
            Text(title).font(.title2.bold()).accessibilityAddTraits(.isHeader)
            if let detail { Text(detail).font(.subheadline).foregroundStyle(.secondary) }
        }
    }

    private func card<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 14, content: content)
            .padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .background(StudioTheme.card, in: RoundedRectangle(cornerRadius: 18))
    }

    @ViewBuilder private func workView(_ work: StudioWork) -> some View {
        let styleStage = work.state.hasPrefix("PREVIEW_") || work.state == "STYLE_READY"
        let heading = work.polling ? work.stateTitle : work.state == "STYLE_READY" ? createText("styleTitle")
            : work.state == "READY" ? createText("resultTitle") : work.stateTitle
        let detail = work.state == "STYLE_READY" ? studioText("chooseStyle") : work.state == "READY" ? work.title : nil
        stepHeader(styleStage ? 1 : 2, title: heading, detail: detail)
        if work.demo == true && model.config?.aiProvider == "demo" {
            Text(studioText("sampleWork")).font(.footnote).foregroundStyle(.secondary)
        }
        if work.polling {
            card {
                ProgressView()
                Text(studioText("mayLeave")).foregroundStyle(.secondary)
                Button(studioText("history"), action: openWorks)
            }
        } else if work.state == "STYLE_READY" {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: 2), spacing: 12) {
                ForEach(work.previewStyles ?? []) { style in
                    VStack(alignment: .leading, spacing: 8) {
                        Button { model.selectedStyle = style.id } label: {
                            StudioImage(api: model.api, path: ["style-previews",work.id,String(style.index)], label: style.title)
                                .overlay(alignment: .topTrailing) {
                                    if model.selectedStyle == style.id {
                                        Image(systemName: "checkmark.circle.fill").symbolRenderingMode(.palette)
                                            .foregroundStyle(.white, StudioTheme.accent).padding(8)
                                    }
                                }
                                .overlay {
                                    RoundedRectangle(cornerRadius: 13).strokeBorder(
                                        model.selectedStyle == style.id ? StudioTheme.accent : .clear, lineWidth: 3)
                                }
                        }.buttonStyle(.plain)
                            .accessibilityLabel(style.title)
                            .accessibilityAddTraits(model.selectedStyle == style.id ? .isSelected : [])
                            .accessibilityIdentifier("studio-style-\(style.index)")
                        Button { enlarged = style } label: {
                            HStack {
                                Text(style.title).font(.subheadline.weight(.semibold)).foregroundStyle(StudioTheme.ink)
                                Spacer(minLength: 3)
                                Image(systemName: "arrow.up.left.and.arrow.down.right").font(.caption)
                            }.frame(minHeight: 36)
                        }.accessibilityLabel(studioFormat("enlargeStyle", style.title))
                    }
                }
            }
            if model.config?.imageGenerationReady == false {
                Text(studioText("providerNotReady")).font(.footnote).accessibilityIdentifier("studio-provider-not-ready")
            }
            primary("makeNine", id: "studio-make-nine") { await model.chooseStyle() }
                .disabled(model.selectedStyle == nil || model.config?.imageGenerationReady == false)
            Button(studioText("cancelPreview"), role: .destructive) { confirmation = .cancel }
        } else if work.state == "READY" {
            result(work)
        } else if !work.polling {
            Button(studioText("refresh")) { Task { await model.refresh() } }
        }
        Divider()
        ViewThatFits(in: .horizontal) {
            HStack { workFooter(work) }
            VStack(alignment: .leading) { workFooter(work) }
        }
    }

    @ViewBuilder private func workFooter(_ work: StudioWork) -> some View {
        Menu {
            Button(studioText("feedback")) { feedbackWork = work }.accessibilityIdentifier("studio-feedback")
            Button(studioText("history"), action: openWorks)
        } label: { Label(createText("resultWorkOptions"), systemImage: "ellipsis.circle") }
        Button(studioText("backToMaker")) { photoItems = []; model.showMaker() }
            .accessibilityIdentifier("studio-back-to-maker")
    }

    @ViewBuilder private func result(_ work: StudioWork) -> some View {
        if canClaim(work) {
            Text(createText("resultClaimHint")).foregroundStyle(.secondary)
        } else if work.allowed.isEmpty {
            Text(createText("resultLockedHint")).foregroundStyle(.secondary)
        } else {
            messagesCard(work)
        }
        LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: 3), spacing: 8) {
            ForEach(1...9, id: \.self) { cell in
                resultCell(cell, work: work)
            }
        }
        if !work.allowed.isEmpty {
            Label(createText("resultShareHint"), systemImage: "arrow.up.right.square")
                .font(.footnote).foregroundStyle(.secondary)
            Menu {
                ForEach(work.allowed, id: \.self) { cell in
                    Button(resultCellLabel(cell, work: work)) { exportCell(cell, work: work) }
                        .accessibilityIdentifier("studio-share-cell-\(cell)")
                }
            } label: { Label(studioText("shareOrSave"), systemImage: "square.and.arrow.up") }
                .accessibilityIdentifier("studio-share")
        }
        if work.unlocked == true {
            card {
                Button {
                    Task {
                        if let bytes = await model.downloadPack(work.id) {
                            packExport = StudioPackExport(filename: "sticker-pack-" + String(work.id.prefix(8)), data: bytes)
                            showPackExporter = true
                        }
                    }
                } label: {
                    Label(createText("savePack"), systemImage: "archivebox")
                }.accessibilityIdentifier("studio-save-pack")
                if model.config?.showsDelivery == true {
                    Button { accountPage = .delivery(work.id) } label: {
                        Label(studioText("emailDelivery"), systemImage: "envelope")
                    }.accessibilityIdentifier("studio-work-delivery")
                }
            }
        }
        if work.unlocked != true { unlockCard(work) }
    }

    private func canClaim(_ work: StudioWork) -> Bool {
        work.state == "READY" && work.free == true && work.allowed.isEmpty
    }

    private var claimBar: some View {
        VStack(spacing: 0) {
            Divider()
            Button { confirmation = .claim } label: {
                Text(studioFormat("claimCount", model.selected.count)).frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent).controlSize(.large).frame(maxWidth: 560)
            .disabled(model.selected.count != 2 || model.busy).accessibilityIdentifier("studio-claim")
            .padding(.horizontal, 20).padding(.vertical, 10)
        }.frame(maxWidth: .infinity).background(.regularMaterial)
    }

    private func resultCellLabel(_ cell: Int, work: StudioWork) -> String {
        if work.allowed.contains(cell) { return currentCopy?.labels[cell] ?? studioFormat("stickerNumber", cell) }
        return String(format: createText(canClaim(work) ? "resultPreviewCell" : "resultLockedCell"), cell)
    }

    private func resultCell(_ cell: Int, work: StudioWork) -> some View {
        let picking = canClaim(work)
        let isAllowed = work.allowed.contains(cell)
        let isSelected = picking && model.selected.contains(cell)
        return Button {
            if isAllowed { exportCell(cell, work: work) }
            else if isSelected { model.selected.remove(cell) }
            else if model.selected.count < 2 { model.selected.insert(cell) }
        } label: {
            Group {
                if isAllowed, let image = currentCopy?.images[cell] {
                    Image(uiImage: image).resizable().scaledToFit().padding(5)
                        .background(StudioTheme.card, in: RoundedRectangle(cornerRadius: 13))
                } else {
                    StudioImage(api: model.api, path: ["files", work.id, "preview-\(cell).jpg"],
                                label: resultCellLabel(cell, work: work))
                }
            }
            .aspectRatio(1, contentMode: .fit)
            .overlay(alignment: .topTrailing) {
                if isSelected || !picking {
                    Image(systemName: isSelected || isAllowed ? "checkmark.circle.fill" : "lock.circle.fill")
                        .symbolRenderingMode(.palette)
                        .foregroundStyle(.white, isAllowed || isSelected ? StudioTheme.accent : .black.opacity(0.65))
                        .padding(6).accessibilityHidden(true)
                }
            }
            .overlay {
                if isSelected { RoundedRectangle(cornerRadius: 13).strokeBorder(StudioTheme.accent, lineWidth: 2) }
            }
        }
        .buttonStyle(.plain).disabled(!picking && !isAllowed)
        .accessibilityLabel(resultCellLabel(cell, work: work))
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("studio-cell-\(cell)")
    }

    private var currentCopy: VerifiedCopy? {
        guard let cachedWork, verifiedCopy?.revision == cachedWork.revision else { return nil }
        return verifiedCopy
    }

    private func loadVerifiedCopy() {
        guard let cachedWork, let library = try? StickerLibrary.shared() else { verifiedCopy = nil; return }
        var images: [Int: UIImage] = [:]
        var labels: [Int: String] = [:]
        for entry in cachedWork.entries {
            if let url = library.verifiedURL(for: entry, revision: cachedWork.revision),
               let image = UIImage(contentsOfFile: url.path) {
                images[entry.cell] = image
                labels[entry.cell] = entry.localizedLabel
            }
        }
        verifiedCopy = VerifiedCopy(revision: cachedWork.revision, images: images, labels: labels)
    }

    private func messagesCard(_ work: StudioWork) -> some View {
        let saved = work.allowed.filter { currentCopy?.images[$0] != nil }.count
        let synced = saved == work.allowed.count
        return card {
            Label(createText(work.unlocked == true ? "resultNineTitle" : "resultTwoTitle"),
                  systemImage: work.unlocked == true ? "lock.open" : "checkmark.circle.fill")
                .font(.headline).foregroundStyle(StudioTheme.accent)
                .accessibilityIdentifier("studio-result-entitlement")
            if synced {
                Text(createText("resultReadyTitle"))
                    .font(.subheadline).foregroundStyle(.secondary)
                    .accessibilityIdentifier("studio-messages-ready")
            } else if saved > 0 {
                Text(String(format: createText("resultStickerCount"), saved))
                    .font(.footnote).foregroundStyle(.secondary)
            }
            Button {
                if synced && activateCachedWork(work) { showMessagesGuide = true }
                else { Task { if await model.addToMessages() { showMessagesGuide = true } } }
            } label: {
                Text(createText(synced ? "resultMessagesAction" : "resultMessagesRefresh"))
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent).controlSize(.large).accessibilityIdentifier("studio-publish")
        }
    }

    private var messagesGuide: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    Image(systemName: "message.fill").font(.largeTitle).foregroundStyle(StudioTheme.accent)
                        .accessibilityHidden(true)
                    Text(createText("resultMessagesHelp")).accessibilityIdentifier("studio-messages-guide")
                    Button {
                        Task { await model.addToMessages() }
                    } label: {
                        Label(createText("resultMessagesRefreshToolbar"), systemImage: "arrow.clockwise")
                    }.disabled(model.busy).accessibilityIdentifier("studio-messages-resync")
                    if let failure = model.failure { Text(failure).foregroundStyle(.red) }
                }.padding(22).frame(maxWidth: 560, alignment: .leading).frame(maxWidth: .infinity, alignment: .center)
            }
            .background(StudioTheme.canvas)
            .navigationTitle(createText("resultMessagesAction")).navigationBarTitleDisplayMode(.inline)
            .toolbar { Button(studioText("done")) { showMessagesGuide = false } }
        }.presentationDetents([.medium, .large])
    }

    @ViewBuilder private func unlockCard(_ work: StudioWork) -> some View {
        let applePurchase = model.config?.usesStoreKit == true
        let hasOffer = model.config?.simulatesOrders == true || applePurchase
        let hasBalance = model.config?.balanceUnlockEnabled == true && (model.account?.packBalance ?? 0) > 0
        if hasOffer || hasBalance {
            card {
                Text(createText("resultUnlockTitle")).font(.headline)
                if work.allowed.count == 2 {
                    Text(createText("resultUnlockRemaining")).font(.subheadline).foregroundStyle(.secondary)
                }
                if hasBalance {
                    Button(studioText("unlockNine")) { confirmation = .unlock }
                        .buttonStyle(.borderedProminent).accessibilityIdentifier("studio-unlock")
                    Text(String(format: createText("resultBalance"), model.account?.packBalance ?? 0))
                        .font(.footnote).foregroundStyle(.secondary)
                }
                if hasOffer {
                    Button(applePurchase ? purchaseText("buySets") : studioText("buyForWork")) { accountPage = .purchase(work.id) }
                        .buttonStyle(.bordered).accessibilityIdentifier("studio-buy-for-work")
                }
            }
        }
    }

    private func exportCell(_ cell: Int, work: StudioWork) {
        Task {
            if let bytes = await model.share(cell) {
                export = StudioExport(id: "sticker-\(work.id.suffix(8))-\(cell)", data: bytes,
                                      title: resultCellLabel(cell, work: work))
            }
        }
    }

    private func primary(_ key: String, id: String, action: @escaping () async -> Void) -> some View {
        Button { Task { await action() } } label: { Text(studioText(key)).frame(maxWidth: .infinity) }
            .buttonStyle(.borderedProminent).controlSize(.large).accessibilityIdentifier(id)
    }
}

private func createText(_ key: String) -> String {
    NSLocalizedString(key, tableName: "CreateFlow", bundle: .main, comment: "")
}

struct StudioPrivacyLink: View {
    @State private var presented = false

    var body: some View {
        Button { presented = true } label: {
            Label(createText("privacyTitle"), systemImage: "hand.raised")
        }
        .accessibilityIdentifier("studio-privacy")
        .sheet(isPresented: $presented) {
            NavigationStack {
                List {
                    ForEach(["photos", "account", "delivery", "retention", "controls"], id: \.self) { section in
                        Section {
                            Text(createText("privacy." + section + ".body"))
                        } header: {
                            Text(createText("privacy." + section + ".title"))
                        }
                    }
                    if let url = Self.publicURL("StickerStudioPrivacyURL") {
                        Link(createText("publicPolicy"), destination: url)
                    }
                    if let url = Self.publicURL("StickerStudioSupportURL") {
                        Link(createText("contactSupport"), destination: url)
                    }
                }
                .navigationTitle(createText("privacyTitle"))
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button(studioText("done")) { presented = false }
                    }
                }
            }
            .accessibilityIdentifier("studio-privacy-sheet")
        }
    }

    private static func publicURL(_ key: String) -> URL? {
        guard let raw = Bundle.main.object(forInfoDictionaryKey: key) as? String,
              let url = URL(string: raw), url.scheme == "https", let host = url.host, !host.isEmpty,
              url.user == nil, url.password == nil else { return nil }
        return url
    }
}

struct StudioSignInForm: View {
    @ObservedObject var model: StudioModel
    @FocusState private var focus: Field?
    private enum Field { case email, code }

    private func requestCode() {
        focus = nil
        Task { await model.requestCode() }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(createText("signInTitle")).font(.headline).accessibilityAddTraits(.isHeader)
            Text(studioText("signinHint")).font(.subheadline).foregroundStyle(.secondary)
            TextField(studioText("email"), text: $model.email)
                .textContentType(.emailAddress).keyboardType(.emailAddress).textInputAutocapitalization(.never)
                .autocorrectionDisabled().textFieldStyle(.roundedBorder).focused($focus, equals: .email)
                .accessibilityIdentifier("studio-email")
            if model.requestedCode {
                TextField(studioText("code"), text: $model.code)
                    .textContentType(.oneTimeCode).keyboardType(.numberPad).textFieldStyle(.roundedBorder)
                    .focused($focus, equals: .code).accessibilityIdentifier("studio-code")
                Button {
                    focus = nil
                    Task { await model.signIn() }
                } label: { Text(studioText("signin")).frame(maxWidth: .infinity) }
                    .buttonStyle(.borderedProminent).controlSize(.large)
                    .disabled(model.code.count != 6).accessibilityIdentifier("studio-signin")
                Button(studioText("resendCode"), action: requestCode)
                    .accessibilityIdentifier("studio-send-code")
            } else {
                Button(action: requestCode) {
                    Label(studioText("sendCode"), systemImage: "envelope").frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent).controlSize(.large)
                .disabled(model.email.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .accessibilityIdentifier("studio-send-code")
            }
            StudioPrivacyLink().font(.footnote)
        }.padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .background(StudioTheme.card, in: RoundedRectangle(cornerRadius: 18))
    }
}

private struct StudioImage: View {
    let api: StudioAPI
    let path: [String]
    var fullSize = false
    let label: String
    @State private var image: UIImage?
    @State private var failed = false
    @State private var attempt = 0

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 13).fill(Color(uiColor: .secondarySystemBackground))
            if let image { Image(uiImage: image).resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius: 13)) }
            else if failed {
                VStack {
                    Image(systemName: "photo.badge.exclamationmark")
                    Text(studioText("retryImage")).font(.caption2)
                }.onTapGesture { attempt += 1 }
            } else { ProgressView() }
        }
        .aspectRatio(1, contentMode: .fit)
        .accessibilityElement(children: .ignore).accessibilityLabel(label)
        .task(id: path.joined(separator: "/") + String(attempt)) {
            image = nil; failed = false
            do {
                let data = try await api.bytes(path, query: fullSize ? [URLQueryItem(name: "full", value: "true")] : [])
                try Task.checkCancellation()
                guard let decoded = UIImage(data: data) else { throw StudioProblem("invalidResponse") }
                image = decoded
            } catch { if !Task.isCancelled { failed = true } }
        }
    }
}

private struct StudioEditablePhoto: Identifiable {
    let id: Int
    let data: Data
}

private struct StudioCrop: View {
    let photo: Data
    let finish: (Data) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var ratio = 1.0
    @State private var zoom = 1.0
    @State private var pan = CGSize.zero
    @GestureState private var drag = CGSize.zero
    @State private var failure = false
    @State private var canvas = CGSize.zero

    var body: some View {
        NavigationStack {
            if let image = UIImage(data: photo), let cg = image.cgImage {
                ScrollView {
                    VStack(spacing: 18) {
                        Picker(studioText("cropRatio"), selection: $ratio) {
                            Text(verbatim: "1:1").tag(1.0)
                            Text(verbatim: "3:4").tag(0.75)
                            Text(verbatim: "4:3").tag(4.0/3)
                        }.pickerStyle(.segmented)
                        GeometryReader { proxy in
                            let frame = proxy.size
                            let box = cropRect(source: image.size, frame: frame)
                            let scale = frame.width / box.width
                            Image(uiImage: image).resizable()
                                .frame(width: image.size.width * scale, height: image.size.height * scale)
                                .position(x: (image.size.width / 2 - box.minX) * scale,
                                          y: (image.size.height / 2 - box.minY) * scale)
                                .frame(width: frame.width, height: frame.height).clipped()
                                .contentShape(Rectangle())
                                .gesture(DragGesture().updating($drag) { value, state, _ in state = value.translation }
                                    .onEnded { value in
                                        // Preserve only the distance actually visible after clamping at the image edges.
                                        let moved = cropRect(source: image.size, frame: frame, offset: value.translation)
                                        pan = CGSize(width: (image.size.width / 2 - moved.midX) * scale,
                                                     height: (image.size.height / 2 - moved.midY) * scale)
                                    })
                                .onAppear { canvas = frame }.onChange(of: frame) { _, next in canvas = next }
                        }.aspectRatio(ratio, contentMode: .fit)
                        Text(studioText("cropHint")).font(.footnote).foregroundStyle(.secondary)
                        Slider(value: $zoom, in: 1...3).accessibilityLabel(studioText("zoom"))
                        if failure { Text(studioText("invalidPhoto")).foregroundStyle(.red) }
                        Button(studioText("applyCrop")) {
                            guard canvas.width > 0, canvas.height > 0 else { return }
                            let rect = cropRect(source: image.size, frame: canvas)
                            guard let cropped = cg.cropping(to: rect.integral),
                                  let data = UIImage(cgImage: cropped).jpegData(compressionQuality: 0.9) else {
                                failure = true; return
                            }
                            finish(data)
                        }.buttonStyle(.borderedProminent).accessibilityIdentifier("studio-apply-crop")
                        Button(studioText("useOriginal")) { finish(photo) }
                    }.padding()
                }.onChange(of: ratio) { _, _ in zoom = 1; pan = .zero }
            } else { Text(studioText("invalidPhoto")) }
        }
        .safeAreaInset(edge: .top) {
            HStack { Text(studioText("crop")).font(.headline); Spacer(); Button(studioText("back")) { dismiss() } }.padding(.horizontal)
        }
    }

    private func cropRect(source: CGSize, frame: CGSize, offset: CGSize? = nil) -> CGRect {
        let scale = max(frame.width / source.width, frame.height / source.height, 0.0001) * zoom
        let w = min(source.width, frame.width / scale), h = min(source.height, frame.height / scale)
        let delta = offset ?? drag
        let x = min(max(0, (source.width - w) / 2 - (pan.width + delta.width) / scale), source.width - w)
        let y = min(max(0, (source.height - h) / 2 - (pan.height + delta.height) / scale), source.height - h)
        return CGRect(x: x, y: y, width: w, height: h)
    }
}

private struct StudioExport: Identifiable, Transferable, FileDocument {
    let id: String
    let data: Data
    static let readableContentTypes: [UTType] = [.png]
    static var transferRepresentation: some TransferRepresentation {
        DataRepresentation(exportedContentType: .png) { file in file.data }.suggestedFileName { $0.id + ".png" }
    }
    let title: String
    init(id: String, data: Data, title: String) {
        self.id = id
        self.data = data
        self.title = title
    }
    init(configuration: ReadConfiguration) throws {
        guard let contents = configuration.file.regularFileContents else { throw StudioProblem("invalidSticker") }
        id = "sticker"; data = contents; title = createText("resultSaveTitle")
    }
    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper { FileWrapper(regularFileWithContents: data) }
}

private struct StudioPackExport: FileDocument {
    static let readableContentTypes: [UTType] = [.zip]
    let filename: String
    let data: Data

    init(filename: String, data: Data) {
        self.filename = filename
        self.data = data
    }

    init(configuration: ReadConfiguration) throws {
        guard let contents = configuration.file.regularFileContents else { throw StudioProblem("invalidResponse") }
        filename = "stickers"
        data = contents
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: data)
    }
}

private struct StudioExportView: View {
    let file: StudioExport
    @Environment(\.dismiss) private var dismiss
    @State private var saving = false
    @State private var failed = false
    var body: some View {
        NavigationStack {
            VStack(spacing: 20) {
                if let image = UIImage(data: file.data) {
                    Image(uiImage: image).resizable().scaledToFit().frame(maxHeight: 280)
                        .accessibilityLabel(file.title)
                }
                Text(file.title).font(.headline)
                ShareLink(item: file, preview: SharePreview(file.title)) {
                    Label(studioText("shareSticker"), systemImage: "square.and.arrow.up")
                }.buttonStyle(.borderedProminent).accessibilityIdentifier("studio-export-share")
                Button(studioText("savePNG")) { saving = true }.accessibilityIdentifier("studio-export-save")
                if failed { Text(studioText("localError")).foregroundStyle(.red) }
            }
            .padding()
            .navigationTitle(createText("resultSaveTitle")).navigationBarTitleDisplayMode(.inline)
            .toolbar { Button(studioText("done")) { dismiss() } }
        }
        .fileExporter(isPresented: $saving, document: file, contentType: .png, defaultFilename: file.id) { result in
            if case let .failure(error) = result, (error as NSError).code != NSUserCancelledError { failed = true }
        }
    }
}

private struct StudioFeedback: View {
    @ObservedObject var model: StudioModel
    let work: StudioWork
    @Environment(\.dismiss) private var dismiss
    @State private var category = "subject"
    @State private var details = ""
    @State private var attempted = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(work.title)
                    Picker(studioText("feedbackCategory"), selection: $category) {
                        ForEach(["subject", "expression", "edges", "other"], id: \.self) { key in
                            Text(studioText("feedback." + key)).tag(key)
                        }
                    }.accessibilityIdentifier("studio-feedback-category")
                    TextField(studioText("feedbackDetails"), text: $details, axis: .vertical)
                        .lineLimit(3...7).accessibilityIdentifier("studio-feedback-description")
                    Text(studioFormat("feedbackLimit", details.unicodeScalars.count))
                        .font(.caption).foregroundStyle(details.unicodeScalars.count > 1000 ? .red : .secondary)
                }
                Section {
                    Button(studioText(attempted ? "feedbackRetry" : "feedbackSubmit")) {
                        attempted = true
                        Task {
                            if await model.sendFeedback(workID: work.id, category: category, description: details) { dismiss() }
                        }
                    }.disabled(model.busy || details.unicodeScalars.count > 1000)
                        .accessibilityIdentifier("studio-feedback-submit")
                    if attempted, let error = model.failure { Text(error).foregroundStyle(.red) }
                }
            }
            .navigationTitle(studioText("feedback"))
            .toolbar { Button(studioText("back")) { dismiss() }.disabled(model.busy) }
        }
    }
}
