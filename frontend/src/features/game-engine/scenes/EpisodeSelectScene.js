import Phaser from 'phaser';
import { startMenuBGM, stopMenuBGM } from '../audio/menuAudio';
import { getSettings } from '../utils/settingsStore';
import { EPISODES } from '../config/episodes';
import { isEpisodeUnlocked, isEpisodeCompleted } from '../utils/progressStore';
import { getVisibleBounds, syncGameSizeToOrientation, pxToWorld } from '../utils/visibleBounds';

export default class EpisodeSelectScene extends Phaser.Scene {
  constructor() {
    super('EpisodeSelectScene');
    this._cells = [];
    this._miniBossItems = [];
    this._lockedToast = null;
  }

  create() {
    // WAJIB di awal - lihat dokumentasi di syncGameSizeToOrientation()
    // (utils/visibleBounds.js). Mencegah "bekas" lebar dunia game dari
    // scene episode landscape sebelumnya menyisakan area hitam kosong
    // tidak simetris di layar pilih episode ini.
    const { width, height } = syncGameSizeToOrientation(this);

    // Idempotent: no-op kalau masih jalan dari Menu; menyalakan lagi
    // kalau sebelumnya dihentikan (mis. pemain baru kembali langsung
    // dari gameplay episode ke sini, melewati MenuScene).
    startMenuBGM(getSettings());

    this.bgRect = this.add.rectangle(0, 0, width, height, 0x12101c).setOrigin(0, 0).setDepth(0);

    this.titleText = this.add
      .text(width / 2, 40, 'PILIH EPISODE', {
        fontFamily: '"Jersey 15", monospace',
        fontSize: `${pxToWorld(this, 28)}px`,
        color: '#ffdd57',
        align: 'center',
        wordWrap: { width: width * 0.9 },
      })
      .setOrigin(0.5)
      .setDepth(1);

    this.backBtn = this.add
      .text(24, 24, '< Menu', {
        fontFamily: '"Pixelify Sans", monospace',
        fontSize: `${pxToWorld(this, 17)}px`,
        color: '#ffffff',
      })
      .setInteractive({ useHandCursor: true })
      .setDepth(1);
    this.backBtn.on('pointerdown', () => this.scene.start('MenuScene'));

    this._buildGrid();

    // Reposisi grid & tombol kembali setiap viewport berubah ukuran,
    // supaya kotak-kotak episode tidak ke luar area yang benar-benar
    // terlihat di layar portrait sempit (di-debounce ringan supaya
    // tidak dihitung ulang berkali-kali di tengah animasi resize).
    this._resizeDebounceTimer = null;
    this._fsTimeout1 = null;
    this._fsTimeout2 = null;
    const applySelectReflow = () => {
      if (!this.sys || !this.sys.settings?.active || !this.scene) return;
      const { width: w, height: h } = syncGameSizeToOrientation(this);
      this.bgRect?.setPosition(0, 0).setSize(w, h).setDisplaySize(w, h).updateDisplayOrigin();

      this._repositionBackButton();
      this._repositionTitle();
      this._repositionGrid();
    };
    this._onResize = () => {
      if (this._resizeDebounceTimer) clearTimeout(this._resizeDebounceTimer);
      this._resizeDebounceTimer = setTimeout(applySelectReflow, 80);
    };
    this._onFullscreenChange = () => {
      applySelectReflow();
      if (this._fsTimeout1) clearTimeout(this._fsTimeout1);
      if (this._fsTimeout2) clearTimeout(this._fsTimeout2);
      this._fsTimeout1 = setTimeout(applySelectReflow, 120);
      this._fsTimeout2 = setTimeout(applySelectReflow, 300);
    };
    this.scale.on('resize', this._onResize);
    window.addEventListener('resize', this._onResize);
    document.addEventListener('fullscreenchange', this._onFullscreenChange);
    document.addEventListener('webkitfullscreenchange', this._onFullscreenChange);
    this.events.once('shutdown', () => {
      if (this._resizeDebounceTimer) clearTimeout(this._resizeDebounceTimer);
      if (this._fsTimeout1) clearTimeout(this._fsTimeout1);
      if (this._fsTimeout2) clearTimeout(this._fsTimeout2);
      this.scale.off('resize', this._onResize);
      window.removeEventListener('resize', this._onResize);
      document.removeEventListener('fullscreenchange', this._onFullscreenChange);
      document.removeEventListener('webkitfullscreenchange', this._onFullscreenChange);
      this._miniBossItems?.forEach((obj) => obj?.destroy?.());
      this._miniBossItems = [];
      if (this._lockedToast) this._lockedToast.destroy();
    });

    this._repositionBackButton();
    this._repositionTitle();
  }

  // Grid enam episode + section khusus Mini Boss, ukuran & posisi dihitung
  // dari area yang BENAR-BENAR terlihat (getVisibleBounds) di KEDUA sumbu.
  _buildGrid() {
    const bounds = getVisibleBounds(this);
    // Dua kolom pada ponsel portrait; tiga kolom pada landscape.
    const isPort = bounds.width < bounds.height * 0.9;
    const cols = isPort ? 2 : 3;
    const rows = Math.ceil(EPISODES.length / cols);

    const headerSpace = 68;
    const bottomMargin = 16;
    const gridTop = Math.max(bounds.top + headerSpace, bounds.top + bounds.height * 0.08);
    const gridBottom = bounds.bottom - bottomMargin;
    const availableWidth = bounds.width * 0.92;
    const totalAvailableH = Math.max(gridBottom - gridTop, 360);

    // Alokasi proporsional: Story Episodes di atas, 2 Bonus Mini Boss Cards di bawah
    const sectionGap = isPort ? 10 : 14;
    const miniBossGap = isPort ? 8 : 14;
    const miniBossCardH = isPort
      ? Math.max(60, Math.min(Math.round(totalAvailableH * 0.12), 76))
      : Math.max(76, Math.min(Math.round(totalAvailableH * 0.22), 112));
    const miniBossSectionH = isPort ? miniBossCardH * 2 + miniBossGap : miniBossCardH;
    const storyAvailableH = totalAvailableH - miniBossSectionH - sectionGap;

    const gap = isPort ? 10 : 16;
    const maxCardW = (availableWidth - gap * (cols - 1)) / cols;
    const maxCardH = (storyAvailableH - gap * (rows - 1)) / rows;

    // Proporsi landscape 16:10 (~1.55) yang pas dengan aspect ratio cutscene game (16:9)
    let cardW = maxCardW;
    let cardH = cardW / 1.55;
    if (cardH > maxCardH) {
      cardH = maxCardH;
      cardW = cardH * 1.55;
    }

    const gridWidth = cardW * cols + gap * (cols - 1);
    const gridHeight = cardH * rows + gap * (rows - 1);
    const startX = bounds.centerX - gridWidth / 2 + cardW / 2;

    const totalContentH = gridHeight + sectionGap + miniBossSectionH;
    const startY = gridTop + Math.max(0, (totalAvailableH - totalContentH) / 2) + cardH / 2;

    this._cells = [];
    this._miniBossItems = [];

    EPISODES.forEach((ep, index) => {
      const col = index % cols;
      const row = Math.floor(index / cols);
      const x = startX + col * (cardW + gap);
      const y = startY + row * (cardH + gap);
      const unlocked = isEpisodeUnlocked(ep.id);
      const cellItems = [];

      // Base card rectangle
      const box = this.add
        .rectangle(x, y, cardW, cardH, unlocked ? 0x161426 : 0x0c0b14, 1)
        .setStrokeStyle(2, unlocked ? 0xffdd57 : 0x333344, unlocked ? 0.9 : 0.4)
        .setDepth(1);
      cellItems.push(box);

      // Mask sudut membulat untuk thumbnail agar pas di dalam kartu
      const maskShape = this.make.graphics();
      maskShape.fillStyle(0xffffff);
      maskShape.fillRoundedRect(x - cardW / 2 + 1, y - cardH / 2 + 1, cardW - 2, cardH - 2, 8);
      const cardMask = maskShape.createGeometryMask();
      cellItems.push(maskShape);

      // Background cutscene / thumbnail (cover penuh dalam kartu dengan mask)
      const thumbKey =
        (ep.cutsceneThumbnail && this.textures.exists(ep.cutsceneThumbnail) && ep.cutsceneThumbnail) ||
        (ep.bgKey && this.textures.exists(ep.bgKey) && ep.bgKey) ||
        null;

      let bgImg = null;
      if (thumbKey) {
        bgImg = this.add.image(x, y, thumbKey).setDepth(1.5);

        // COVER + Mask: mengisi penuh kartu tanpa ruang kosong, tanpa distorsi
        const scaleX = (cardW - 2) / bgImg.width;
        const scaleY = (cardH - 2) / bgImg.height;
        const coverScale = Math.max(scaleX, scaleY);
        bgImg.setScale(coverScale);
        bgImg.setMask(cardMask);

        if (!unlocked) {
          bgImg.setAlpha(0.28).setTint(0x64748b);
        } else {
          bgImg.setAlpha(0.92);
        }
        cellItems.push(bgImg);
      }

      // Dark overlay pada bagian bawah kartu agar teks kontras dan tajam
      const bottomOverlay = this.add
        .rectangle(
          x,
          y + cardH * 0.23,
          cardW - 2,
          cardH * 0.54,
          0x070712,
          unlocked ? 0.78 : 0.86,
        )
        .setDepth(2);
      bottomOverlay.setMask(cardMask);
      cellItems.push(bottomOverlay);

      // Episode badge di bagian atas kartu
      const badge = this.add
        .text(x, y - cardH * 0.3, `EPISODE ${ep.id}`, {
          fontFamily: '"Jersey 15", monospace',
          fontSize: `${Math.max(15, Math.round(cardH * 0.17))}px`,
          color: unlocked ? '#ffdd57' : '#94a3b8',
          backgroundColor: unlocked ? '#0f0f22d9' : '#090914cc',
          padding: { x: 9, y: 3 },
        })
        .setOrigin(0.5)
        .setDepth(3);
      cellItems.push(badge);

      // Judul episode (tampil baik saat terbuka maupun terkunci)
      const labelText = this.add
        .text(x, y + cardH * 0.18, ep.title, {
          fontFamily: '"Pixelify Sans", monospace',
          fontSize: `${Math.max(13, Math.round(cardH * 0.125))}px`,
          fontStyle: '700',
          color: unlocked ? '#ffffff' : '#94a3b8',
          align: 'center',
          wordWrap: { width: cardW * 0.9 },
        })
        .setOrigin(0.5)
        .setDepth(3);
      cellItems.push(labelText);

      if (unlocked) {
        const statusLabel = this.add
          .text(x, y + cardH * 0.37, 'TERBUKA - KLIK UNTUK MAIN', {
            fontFamily: '"Pixelify Sans", monospace',
            fontSize: `${Math.max(10, Math.round(cardH * 0.085))}px`,
            fontStyle: '600',
            color: '#4ade80',
            align: 'center',
          })
          .setOrigin(0.5)
          .setDepth(3);
        cellItems.push(statusLabel);

        box.setInteractive({ useHandCursor: true });
        const goToIntro = () => this.scene.start('EpisodeIntroScene', { episodeId: ep.id });
        box.on('pointerdown', goToIntro);
        box.on('pointerover', () => {
          box.setStrokeStyle(3, 0xffea79, 1);
          box.setFillStyle(0x28233f, 1);
          if (bgImg) bgImg.setAlpha(1.0);
        });
        box.on('pointerout', () => {
          box.setStrokeStyle(2, 0xffdd57, 0.9);
          box.setFillStyle(0x161426, 1);
          if (bgImg) bgImg.setAlpha(0.92);
        });
      } else {
        // Ikon gembok vektor bersih (tanpa emoji) + label TERKUNCI
        const lockGfx = this.add.graphics().setDepth(3);
        const r = Math.max(8, Math.round(cardH * 0.065));
        const lx = x;
        const ly = y - cardH * 0.04;
        lockGfx.lineStyle(2.2, 0x94a3b8, 0.85);
        lockGfx.strokeCircle(lx, ly - r * 0.65, r * 0.55);
        lockGfx.fillStyle(0x1e293b, 0.95);
        lockGfx.fillRoundedRect(lx - r * 0.85, ly - r * 0.2, r * 1.7, r * 1.35, 3);
        lockGfx.strokeRoundedRect(lx - r * 0.85, ly - r * 0.2, r * 1.7, r * 1.35, 3);
        cellItems.push(lockGfx);

        const lockLabel = this.add
          .text(x, y + cardH * 0.37, 'TERKUNCI', {
            fontFamily: '"Jersey 15", monospace',
            fontSize: `${Math.max(13, Math.round(cardH * 0.11))}px`,
            color: '#64748b',
            align: 'center',
          })
          .setOrigin(0.5)
          .setDepth(3);
        cellItems.push(lockLabel);
      }

      this._cells.push({ items: cellItems, episodeId: ep.id });
    });

    // ==============================================================
    // SEKSI KHUSUS: 2 BONUS MINI BOSS (Terbuka setelah Episode 6)
    // ==============================================================
    const isBossUnlocked = isEpisodeCompleted(6);
    const mbItems = [];
    const miniBossTopY = startY + (gridHeight - cardH / 2) + sectionGap;

    const cardsConfig = [
      {
        bgKey: this.textures.exists('runner-road') ? 'runner-road' : null,
        badgeText: isBossUnlocked ? 'BONUS MINI BOSS 1 • RUNNER' : 'BONUS MINI BOSS 1',
        titleText: 'Sprint of Truth (Runner)',
        descText: isBossUnlocked
          ? 'Lari, hindari duri & drone, dan kalahkan Bayangan Intimidasi lewat kuis asertif!'
          : 'Selesaikan Episode 6 untuk membuka Bonus Mini Boss Runner.',
        strokeUnlocked: 0x10b981,
        btnFill: 0x064e3b,
        btnStroke: 0x10b981,
        onLaunch: () => {
          stopMenuBGM();
          this.scene.start('RunnerScene', {
            episodeId: 6,
            isLastEpisode: true,
            mode: 'runner',
          });
        },
      },
      {
        bgKey: this.textures.exists('miniboss-confrontation-cg') ? 'miniboss-confrontation-cg' : null,
        badgeText: isBossUnlocked ? 'BONUS MINI BOSS 2 • KETIKAN' : 'BONUS MINI BOSS 2',
        titleText: 'Konfrontasi Reno (Ketikan)',
        descText: isBossUnlocked
          ? 'Balas 5 provokasi Reno dengan ketikan asertif dan jaga bar emosi tetap tenang!'
          : 'Selesaikan Episode 6 untuk membuka Bonus Mini Boss Ketikan.',
        strokeUnlocked: 0xa855f7,
        btnFill: 0x4c1d95,
        btnStroke: 0xa855f7,
        onLaunch: () => {
          stopMenuBGM();
          this.scene.start('MiniBossScene', {
            episodeId: 6,
            isLastEpisode: true,
          });
        },
      },
    ];

    if (isPort) {
      cardsConfig.forEach((cfg, idx) => {
        const cardY = miniBossTopY + miniBossCardH / 2 + idx * (miniBossCardH + miniBossGap);
        this._buildMiniBossCard({
          ...cfg,
          x: bounds.centerX,
          y: cardY,
          w: gridWidth,
          h: miniBossCardH,
          isUnlocked: isBossUnlocked,
          isPort: true,
          itemsOut: mbItems,
        });
      });
    } else {
      const halfW = (gridWidth - miniBossGap) / 2;
      const cardY = miniBossTopY + miniBossCardH / 2;
      cardsConfig.forEach((cfg, idx) => {
        const cardX =
          idx === 0
            ? bounds.centerX - halfW / 2 - miniBossGap / 2
            : bounds.centerX + halfW / 2 + miniBossGap / 2;
        this._buildMiniBossCard({
          ...cfg,
          x: cardX,
          y: cardY,
          w: halfW,
          h: miniBossCardH,
          isUnlocked: isBossUnlocked,
          isPort: false,
          itemsOut: mbItems,
        });
      });
    }

    this._miniBossItems = mbItems;
  }

  _buildMiniBossCard({
    x,
    y,
    w,
    h,
    isUnlocked,
    isPort,
    bgKey,
    badgeText,
    titleText,
    descText,
    strokeUnlocked,
    btnFill,
    btnStroke,
    onLaunch,
    itemsOut,
  }) {
    const mbBox = this.add
      .rectangle(x, y, w, h, isUnlocked ? 0x161226 : 0x0c0b14, 1)
      .setStrokeStyle(isUnlocked ? 2.2 : 1.5, isUnlocked ? strokeUnlocked : 0x333344, isUnlocked ? 0.95 : 0.45)
      .setDepth(1);
    itemsOut.push(mbBox);

    const mbMaskShape = this.make.graphics();
    mbMaskShape.fillStyle(0xffffff);
    mbMaskShape.fillRoundedRect(x - w / 2 + 1, y - h / 2 + 1, w - 2, h - 2, 8);
    const mbMask = mbMaskShape.createGeometryMask();
    itemsOut.push(mbMaskShape);

    if (bgKey) {
      const roadImg = this.add.image(x, y, bgKey).setDepth(1.2).setMask(mbMask);
      const sX = w / roadImg.width;
      const sY = h / roadImg.height;
      roadImg.setScale(Math.max(sX, sY));
      roadImg.setAlpha(isUnlocked ? 0.32 : 0.08);
      itemsOut.push(roadImg);
    }

    const mbOverlay = this.add
      .rectangle(x, y, w, h, isUnlocked ? 0x100b1d : 0x070712, isUnlocked ? 0.8 : 0.88)
      .setDepth(1.4)
      .setMask(mbMask);
    itemsOut.push(mbOverlay);

    const showThumb = !isPort && w >= 330;
    const showRightCta = !isPort && w >= 340;
    const thumbBoxSize = showThumb ? Math.max(40, Math.round(h * 0.68)) : 0;
    const leftPad = showThumb ? 12 + thumbBoxSize + 12 : 14;

    if (showThumb) {
      const thumbBoxX = x - w / 2 + thumbBoxSize / 2 + 12;
      const thumbBoxBg = this.add
        .rectangle(thumbBoxX, y, thumbBoxSize, thumbBoxSize, isUnlocked ? 0x22153b : 0x161722, 0.95)
        .setStrokeStyle(1.5, isUnlocked ? strokeUnlocked : 0x475569, isUnlocked ? 0.8 : 0.4)
        .setDepth(2);
      itemsOut.push(thumbBoxBg);

      const questionIcon = this.add
        .text(thumbBoxX, y, '?', {
          fontFamily: '"Pixelify Sans", monospace',
          fontSize: `${Math.round(thumbBoxSize * 0.56)}px`,
          fontStyle: '700',
          color: isUnlocked ? '#f8fafc' : '#64748b',
        })
        .setOrigin(0.5)
        .setDepth(2.5);
      itemsOut.push(questionIcon);
    }

    const textLeft = x - w / 2 + leftPad;
    const ctaSpace = showRightCta ? 122 : 14;
    const maxTextW = Math.max(130, w - leftPad - ctaSpace);

    const mbBadge = this.add
      .text(textLeft, y - h * 0.28, badgeText, {
        fontFamily: '"Jersey 15", monospace',
        fontSize: `${Math.max(11, Math.round(h * 0.14))}px`,
        color: isUnlocked ? '#ffdd57' : '#94a3b8',
        backgroundColor: isUnlocked ? '#2a163dd4' : '#141422cc',
        padding: { x: 6, y: 1 },
      })
      .setOrigin(0, 0.5)
      .setDepth(3);
    itemsOut.push(mbBadge);

    const mbTitle = this.add
      .text(textLeft, y - h * 0.02, titleText, {
        fontFamily: '"Pixelify Sans", monospace',
        fontSize: `${Math.max(13, Math.round(h * 0.19))}px`,
        fontStyle: '700',
        color: isUnlocked ? '#ffffff' : '#94a3b8',
        wordWrap: { width: maxTextW },
      })
      .setOrigin(0, 0.5)
      .setDepth(3);
    itemsOut.push(mbTitle);

    const mbDesc = this.add
      .text(textLeft, y + h * 0.27, descText, {
        fontFamily: '"Pixelify Sans", monospace',
        fontSize: `${Math.max(9.5, Math.round(h * 0.12))}px`,
        color: isUnlocked ? '#cbd5e1' : '#64748b',
        wordWrap: { width: maxTextW },
      })
      .setOrigin(0, 0.5)
      .setDepth(3);
    itemsOut.push(mbDesc);

    if (showRightCta) {
      const rightX = x + w / 2 - 64;
      if (isUnlocked) {
        const playBtn = this.add
          .rectangle(rightX, y - h * 0.04, 102, Math.round(h * 0.42), btnFill, 1)
          .setStrokeStyle(1.6, btnStroke)
          .setDepth(3);
        itemsOut.push(playBtn);

        const playText = this.add
          .text(rightX, y - h * 0.04, 'MAIN >', {
            fontFamily: '"Pixelify Sans", monospace',
            fontSize: `${Math.max(11, Math.round(h * 0.16))}px`,
            fontStyle: '700',
            color: '#ffffff',
          })
          .setOrigin(0.5)
          .setDepth(4);
        itemsOut.push(playText);

        const statusTag = this.add
          .text(rightX, y + h * 0.3, 'TERBUKA', {
            fontFamily: '"Pixelify Sans", monospace',
            fontSize: `${Math.max(9.5, Math.round(h * 0.1))}px`,
            fontStyle: '600',
            color: '#4ade80',
          })
          .setOrigin(0.5)
          .setDepth(4);
        itemsOut.push(statusTag);
      } else {
        const lockLabel = this.add
          .text(rightX, y, 'TERKUNCI', {
            fontFamily: '"Jersey 15", monospace',
            fontSize: `${Math.max(12, Math.round(h * 0.15))}px`,
            color: '#64748b',
          })
          .setOrigin(0.5)
          .setDepth(3);
        itemsOut.push(lockLabel);
      }
    }

    mbBox.setInteractive({ useHandCursor: true });
    if (isUnlocked) {
      mbBox.on('pointerdown', onLaunch);
      mbBox.on('pointerover', () => {
        mbBox.setStrokeStyle(2.8, 0xffdd57, 1);
        mbBox.setFillStyle(0x241d3d, 1);
      });
      mbBox.on('pointerout', () => {
        mbBox.setStrokeStyle(2.2, strokeUnlocked, 0.95);
        mbBox.setFillStyle(0x161226, 1);
      });
    } else {
      mbBox.on('pointerdown', () => {
        this.tweens.killTweensOf(mbBox);
        this.tweens.add({
          targets: mbBox,
          x: x + 5,
          duration: 40,
          yoyo: true,
          repeat: 3,
          onComplete: () => mbBox.setPosition(x, y),
        });

        if (this._lockedToast) {
          this._lockedToast.destroy();
          this._lockedToast = null;
        }
        const toast = this.add
          .text(
            x,
            y,
            'Selesaikan Episode 6 untuk membuka Bonus Mini Boss!',
            {
              fontFamily: '"Pixelify Sans", monospace',
              fontSize: '12px',
              color: '#fca5a5',
              backgroundColor: '#1e1b4bee',
              padding: { x: 12, y: 6 },
              align: 'center',
              wordWrap: { width: Math.max(160, w - 24) },
            },
          )
          .setOrigin(0.5)
          .setDepth(10);
        this._lockedToast = toast;
        itemsOut.push(toast);

        this.time.delayedCall(1900, () => {
          if (toast?.active) {
            this.tweens.add({
              targets: toast,
              alpha: 0,
              duration: 250,
              onComplete: () => toast.destroy(),
            });
          }
        });
      });
    }
  }

  _repositionGrid() {
    this._cells?.forEach((cell) => {
      cell.items?.forEach((obj) => obj?.destroy?.());
    });
    this._cells = [];
    this._miniBossItems?.forEach((obj) => obj?.destroy?.());
    this._miniBossItems = [];
    if (this._lockedToast) {
      this._lockedToast.destroy();
      this._lockedToast = null;
    }
    this._buildGrid();
  }

  _repositionBackButton() {
    const bounds = getVisibleBounds(this);
    this.backBtn?.setFontSize(pxToWorld(this, 17));
    this.backBtn?.setPosition(bounds.left + 24, bounds.top + 24);
  }

  _repositionTitle() {
    const bounds = getVisibleBounds(this);
    this.titleText?.setFontSize(pxToWorld(this, 28));
    this.titleText?.setWordWrapWidth(bounds.width * 0.9);
    this.titleText?.setPosition(bounds.centerX, bounds.top + 40);
  }
}
