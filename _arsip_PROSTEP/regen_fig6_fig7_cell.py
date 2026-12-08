# Paste as a new cell at the end of trinity_flood_v4_2.ipynb (after section 5.4) and run it.
# Regenerates Fig. 6 and Fig. 7 of the data article with ConvLSTM and DA-ResUNet-T only, English labels.
ART_DL = ['ConvLSTM', 'DA-ResUNet-T']
ART_CAND = ['LightGBM', 'ConvLSTM', 'DA-ResUNet-T']
ART_STRATA = {'Semua': 'All land pixels', 'Zona dinamis': 'Dynamic zone', 'Genangan baru': 'New inundation'}

# Fig. 6: training curves (mean over seeds, band = min-max between seeds)
fig, axes = plt.subplots(1, 3, figsize=(16.5, 4.5))
for ax, col, title in zip(axes, ['train_loss', 'val_PR_AUC', 'val_F1'],
                          ['Training loss (focal + Dice)', 'Validation PR-AUC', 'Validation F1']):
    for name in ART_DL:
        d = pd.concat({s: CURVES[(name, s)].set_index('epoch')[col] for s in SEEDS}, axis=1)
        ax.plot(d.index, d.mean(1), 'o-', ms=3, color=PAL[name], label=name)
        ax.fill_between(d.index, d.min(1), d.max(1), color=PAL[name], alpha=0.15)
    ax.set(title=title, xlabel='Epoch')
    ax.grid(alpha=0.3)
    ax.legend(fontsize=9)
plt.tight_layout()
fig.savefig(FIG_DIR / 'Figure_6.png', dpi=300, bbox_inches='tight')
plt.show()

# Fig. 7: precision-recall curves per subset
fig, axes = plt.subplots(1, 3, figsize=(19.5, 5.5))
for ax, (s, label) in zip(axes, ART_STRATA.items()):
    for n in ART_CAND:
        pos, neg = PRC[(n, s)]
        tp, fp = np.cumsum(pos[0, ::-1]), np.cumsum(neg[0, ::-1])
        ax.plot(tp / max(tp[-1], 1), tp / np.maximum(tp + fp, 1e-12), lw=2, color=PAL[n],
                label=f'{n} AP={POINT[(n, s)]["PR_AUC"]:.3f}')
    for n in BINARY:
        r = POINT[(n, s)]
        ax.scatter(r['Recall'], r['Precision'], marker='*', s=200, color=PAL[n], zorder=5, label=n)
    ax.axhline(Y_TEST[STRATA[s]].mean(), ls='--', color='gray', label='Share of water pixels')
    ax.set(xlabel='Recall', ylabel='Precision', title=label, xlim=(0, 1), ylim=(0, 1.02))
    ax.grid(alpha=0.3)
    ax.legend(fontsize=9)
plt.tight_layout()
fig.savefig(FIG_DIR / 'Figure_7.png', dpi=300, bbox_inches='tight')
plt.show()
