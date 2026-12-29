//! Patch 37.2.2 (Season 15: Warped Empire) Phase C:
//! - 2 new heroes (`BG37_HERO_300p` Vanessa the Ringleader, `BG37_HERO_301p` Eternus)
//! - Remaining 74 Timewarp minions & spells (the 5 HeroPowerSpells live in `hero_powers.rs`,
//!   and `BG37_Giant_882` / `BG37_Giant_885` live in `patch_372.rs`).

use super::gifts::{gifted_options, window_gifts};
use super::*;

const BONUS_MASK: u32 = Kw::TAUNT.0
    | Kw::DIVINE_SHIELD.0
    | Kw::WINDFURY.0
    | Kw::REBORN.0
    | Kw::VENOMOUS.0
    | Kw::STEALTH.0;

const COMMAND_ELEMENTS: &str = "BG37_894";
const DRAGONSTORM: &str = "BG37_311";
const ECHOING_ROAR: &str = "BG28_814";
const GOLDRINN_BLESSING: &str = "BG37_320";
const BANANA: &str = "BG28_897";
const CORRUPTED_COIN: &str = "BG36_303";
const GROWING_OOZE: &str = "BG36_305";
const SANCTIFY: &str = "BG33_817";
const PLANT: &str = "UNG_999t2t1";
const INVOCATIONS: [&str; 4] = ["BG37_891", "BG37_892", "BG37_893", "BG37_890"];
const SATELLITE: &str = "BG31_171t";

fn discover_gifted_tw(
    c: &mut Ctx,
    side: Side,
    source: CardId,
    pred: impl Fn(&crate::cards::CardDef) -> bool,
) {
    let turn = c.g.turn;
    let cands: Vec<CardId> = c
        .g
        .universe
        .iter()
        .copied()
        .filter(|x| {
            let def = db().get(*x);
            pred(def) && crate::recruit::gift_discoverable(def, turn)
        })
        .collect();
    if cands.is_empty() {
        return;
    }
    let gifts = window_gifts(c);
    let options = gifted_options(c, side, &cands, 3, &gifts, Races::NONE, false);
    if !options.is_empty() {
        c.offer_discover(side, source, options);
    }
}

fn most_common_race(c: &Ctx, side: Side) -> Races {
    let mut counts = [0u32; Races::COUNT];
    for m in &c.boards[side] {
        for r in m.races.iter() {
            if let Some(i) = r.index() {
                counts[i] += 1;
            }
        }
    }
    let best_i = (0..Races::COUNT).max_by_key(|&i| counts[i]).unwrap_or(0);
    if counts[best_i] == 0 {
        Races::NONE
    } else {
        Races(1 << best_i)
    }
}

fn give_bonus_mask(c: &mut Ctx, eid: EntityId, kw: Kw) {
    let masked = Kw(kw.0 & BONUS_MASK);
    if masked.0 != 0 {
        c.give_kw(eid, masked);
    }
}

fn cast_random_invocation(c: &mut Ctx, side: Side, target: EntityId) {
    let pick = INVOCATIONS[c.g.rng.below(INVOCATIONS.len())];
    c.cast_spell(side, cid(pick), 0, target, 0);
}

fn give_magnetic_mech(c: &mut Ctx, side: Side, n: i32) {
    for _ in 0..n {
        if let Some(id) = c
            .random_minion(|d| d.races.intersects(Races::MECH) && d.kw.has(Kw::MAGNETIC))
        {
            c.give_card(side, id);
        }
    }
}

fn add_shop_card(c: &mut Ctx, side: Side, card: CardId) {
    let can_add = c
        .player_ref(side)
        .is_some_and(|p| p.shop.len() < c.g.cfg.shop_max_cards + 2);
    if can_add {
        let sid = c.g.alloc_eid();
        let item = if db().get(card).is_minion() {
            Item::Minion(c.new_minion(side, card))
        } else {
            Item::spell(card)
        };
        if let Some(p2) = c.player(side) {
            p2.shop.push(crate::state::ShopSlot::new(sid, item));
        }
    }
}

fn double_minion_stats(c: &mut Ctx, eid: EntityId) {
    if let Some((a, h)) = c.minion(eid).map(|m| (m.atk.max(0), m.max_hp.max(0))) {
        c.buff(eid, a, h);
    }
}

fn is_timewarped(card: CardId) -> bool {
    db().get(card).pools.timewarp
}

fn sp(f: crate::script::FxT) -> Script {
    Script {
        spell: Some(f),
        ..E
    }
}

fn tsp(spec: TargetSpec, f: crate::script::FxT) -> Script {
    Script {
        spell: Some(f),
        spell_target: spec,
        ..E
    }
}

fn passive(s: Script) -> Script {
    Script {
        flags: s.flags | flag::PASSIVE,
        hero_power_uses: 0,
        ..s
    }
}

pub fn scripts() -> Vec<(&'static str, Script)> {
    vec![
        // ==================== 2 New Heroes (37.2.2) ====================
        // BG37_HERO_300p 战术利刃 (Vanessa the Ringleader, 2g): Discover a Tier 1 minion (improves by each minion bought this turn).
        (
            "BG37_HERO_300p",
            Script {
                hero_power: Some(|c, me, _| {
                    let bought = c
                        .power_mut(me.side, me.card)
                        .map(|h| h.counter)
                        .unwrap_or(0);
                    let tier = (1 + bought).clamp(1, 6) as u8;
                    c.discover_minion(me.side, me.card, 3, |d| d.tier == tier);
                }),
                on_event: Some(|c, me, e| {
                    if let Event::Bought { side, card, .. } = e
                        && *side == me.side
                        && db().get(*card).is_minion()
                    {
                        if let Some(h) = c.power_mut(me.side, me.card) {
                            h.counter += 1;
                        }
                    }
                }),
                start_of_turn: Some(|c, me| {
                    if let Some(h) = c.power_mut(me.side, me.card) {
                        h.counter = 0;
                    }
                }),
                listens: ev::BOUGHT,
                shown: Some(|c, sh| {
                    let tier = (1 + c.power_counter(sh.side, sh.card)).clamp(1, 6);
                    vec![tier]
                }),
                ..E
            },
        ),
        // BG37_HERO_301p 永恒黎明 (Eternus, 0g passive): Visit Major Timewarp on Turn 1; cards bought wait until 45 Gold spent.
        // Simplified note: grants Major Timewarp visit immediately on Turn 1 with normal Chronum & tracks 45-gold counter.
        (
            "BG37_HERO_301p",
            passive(Script {
                start_of_turn: Some(|c, me| {
                    if c.g.turn == 1 {
                        super::timewarp::open(c, me.side, true);
                    }
                }),
                on_event: Some(|c, me, e| {
                    if let Event::GoldSpent { side, amount } = e
                        && *side == me.side
                        && *amount > 0
                    {
                        if let Some(h) = c.power_mut(me.side, me.card) {
                            h.counter = (h.counter + *amount).min(45);
                        }
                    }
                }),
                listens: ev::GOLD_SPENT,
                shown: Some(|c, sh| {
                    vec![(45 - c.power_counter(sh.side, sh.card)).max(0)]
                }),
                ..E
            }),
        ),

        // ==================== 74 Timewarp Cards (37.2.2) ====================
        // 1. BG37_170 时空扭曲健身肌器人 (T3 Mech 6/6)
        (
            "BG37_170",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Magnetized { side, host, .. } = e
                        && *side == me.side
                        && *host == me.eid
                        && c.counter_perm(me.side, me.eid, 1) == 3
                    {
                        double_minion_stats(c, me.eid);
                    }
                }),
                listens: ev::MAGNETIZED,
                ..E
            },
        ),
        // 2. BG37_176 时空扭曲强光护卫 (T5 Mech 7/7)
        (
            "BG37_176",
            Script {
                innate: Kw::DIVINE_SHIELD,
                on_event: Some(|c, me, e| {
                    if let Event::ShieldLost { side, .. } = e
                        && *side == me.side
                    {
                        let atk = 5 * me.g();
                        c.buff(me.eid, atk, 0);
                    }
                }),
                listens: ev::SHIELD_LOST,
                ..E
            },
        ),
        // 3. BG37_181 时空扭曲机鱼圣者 (T5 Mech 12/5)
        (
            "BG37_181",
            Script {
                innate: Kw::DIVINE_SHIELD,
                on_event: Some(|c, me, e| {
                    if let Event::ShieldLost { side, eid } = e
                        && *side == me.side
                        && *eid != me.eid
                    {
                        c.give_kw(me.eid, Kw::DIVINE_SHIELD);
                    }
                }),
                listens: ev::SHIELD_LOST,
                ..E
            },
        ),
        // 4. BG37_Giant_830 时空扭曲雷霆骑士 (T5 Elem 5/5)
        (
            "BG37_Giant_830",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(COMMAND_ELEMENTS));
                    }
                }),
                deathrattle: Some(|c, me| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(COMMAND_ELEMENTS));
                    }
                }),
                ..E
            },
        ),
        // 5. BG37_Giant_831 时空扭曲虚空构造体 (T5 Elem 8/8)
        (
            "BG37_Giant_831",
            Script {
                activate: Some((1, TargetSpec::None, |c, me, _| {
                    let mult = me.g();
                    if let Some(p) = c.player(me.side) {
                        for s in p.shop.iter_mut() {
                            if let Some(m) = s.item.as_minion_mut() {
                                let a = m.atk.max(0).saturating_mul(mult);
                                let h = m.max_hp.max(0).saturating_mul(mult);
                                m.atk = m.atk.saturating_add(a);
                                m.hp = m.hp.saturating_add(h);
                                m.max_hp = m.max_hp.saturating_add(h);
                            }
                        }
                    }
                })),
                ..E
            },
        ),
        // 6. BG37_Giant_801 时空扭曲投喂手 (T5 Murloc 5/5)
        (
            "BG37_Giant_801",
            Script {
                battlecry: Some(|c, me, t| {
                    if t != me.eid {
                        if let Some(m) = c.find_any_mut(t) {
                            make_golden(m);
                        }
                    }
                }),
                battlecry_target: TargetSpec::FriendlyRaceOther(Races::MURLOC),
                ..E
            },
        ),
        // 7. BG37_Giant_810 时空扭曲獠牙队长 (T5 Quilboar 9/6)
        (
            "BG37_Giant_810",
            Script {
                on_event: Some(|c, me, e| {
                    gold_counter(c, me, e, 5, |c, me| {
                        let n = me.g();
                        for eid in c.friendly_where(me.side, |m| m.is(Races::QUILBOAR)) {
                            gems_on(c, me.side, eid, n);
                        }
                    });
                }),
                listens: ev::GOLD_SPENT,
                ..E
            },
        ),
        // 8. BG37_Giant_820 时空扭曲中士 (T5 Undead 8/5)
        (
            "BG37_Giant_820",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, target, .. } = e
                        && *side == me.side
                        && *target == me.eid
                    {
                        c.counter_perm(me.side, me.eid, 1);
                    }
                }),
                deathrattle: Some(|c, me| {
                    let hp = (3 + c.counter_perm(me.side, me.eid, 0)) * me.g();
                    for eid in c.friendly_where(me.side, |m| m.eid != me.eid) {
                        c.buff(eid, 0, hp);
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // 9. BG37_Giant_891 时空扭曲氏族训练官 (T3 4/4): Activate(3): Double stats of two lowest-Attack minions.
        (
            "BG37_Giant_891",
            Script {
                activate: Some((3, TargetSpec::None, |c, me, _| {
                    let mut list: Vec<(EntityId, i32)> = c
                        .boards[me.side]
                        .iter()
                        .filter(|m| m.alive())
                        .map(|m| (m.eid, m.atk))
                        .collect();
                    list.sort_by_key(|x| x.1);
                    let take = (2 * me.g()) as usize;
                    for (eid, _) in list.into_iter().take(take) {
                        double_minion_stats(c, eid);
                    }
                })),
                ..E
            },
        ),
        // 10. BG37_Giant_892 时空扭曲瓦洛 (T5 10/10, Dark Gift): Activate(3): Discover Tier 4+ of most common type with Dark Gift.
        (
            "BG37_Giant_892",
            Script {
                activate: Some((3, TargetSpec::None, |c, me, _| {
                    let r = most_common_race(c, me.side);
                    for _ in 0..me.g() {
                        discover_gifted_tw(c, me.side, me.card, |d| {
                            d.tier >= 4 && (r.is_none() || d.races.intersects(r))
                        });
                    }
                })),
                ..E
            },
        ),
        // 11. BG37_Giant_806 时空扭曲柔术鱼人 (T3 Murloc 4/8)
        (
            "BG37_Giant_806",
            Script {
                rally: Some(|c, me, _| {
                    let g = me.g();
                    c.bump_player_stat(me.side, |st| {
                        st.spell_atk = st.spell_atk.saturating_add(g);
                        st.spell_hp = st.spell_hp.saturating_add(g);
                    });
                }),
                ..E
            },
        ),
        // 12. BG37_Giant_835 时空扭曲喷涌元素 (T3 Elem 6/6)
        (
            "BG37_Giant_835",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Played { side, eid, played } = e
                        && *side == me.side
                        && played.races.intersects(Races::ELEMENTAL)
                    {
                        for _ in 0..me.g() {
                            cast_random_invocation(c, me.side, *eid);
                        }
                    }
                }),
                listens: ev::PLAYED,
                ..E
            },
        ),
        // 13. BG37_Giant_836 时空扭曲雪崩召唤者 (T3 Elem 4/6)
        (
            "BG37_Giant_836",
            Script {
                activate: Some((0, TargetSpec::FriendlyOther, |c, me, t| {
                    let kw = c.minion(t).map(|m| m.kw).unwrap_or(Kw::NONE);
                    if c.consume_friendly(me.side, me.eid, t, me.g()).is_some() {
                        give_bonus_mask(c, me.eid, kw);
                    }
                })),
                ..E
            },
        ),
        // 14. BG37_Giant_815 时空扭曲野猪预言者 (T3 Quilboar 4/8)
        (
            "BG37_Giant_815",
            Script {
                innate: Kw::TAUNT,
                on_event: Some(|c, me, e| {
                    if let Event::Played { side, played, .. } = e
                        && *side == me.side
                        && played.races.intersects(Races::QUILBOAR)
                    {
                        let g = me.g();
                        for _ in 0..g {
                            c.give_card(me.side, cid(BLOOD_GEM));
                        }
                        gems_on(c, me.side, me.eid, g);
                    }
                }),
                listens: ev::PLAYED,
                ..E
            },
        ),
        // 15. BG37_Giant_816 时空扭曲废料铁匠 (T3 Quilboar 7/3)
        (
            "BG37_Giant_816",
            Script {
                battlecry: Some(|c, me, _| {
                    let g = me.g();
                    for _ in 0..g {
                        c.give_card(me.side, cid(BLOOD_GEM));
                    }
                    let opts = [Kw::TAUNT, Kw::DIVINE_SHIELD, Kw::REBORN];
                    let kw = opts[c.g.rng.below(opts.len())];
                    if let Some(t) = c
                        .friendly_where(me.side, |m| m.is(Races::QUILBOAR))
                        .into_iter()
                        .next()
                    {
                        c.give_kw(t, kw);
                    }
                }),
                deathrattle: Some(|c, me| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(BLOOD_GEM));
                    }
                }),
                ..E
            },
        ),
        // 16. BG37_Giant_895 时空扭曲高级侦查员 (T3 7/7, Dark Gift)
        (
            "BG37_Giant_895",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Sold { side, eid, .. } = e
                        && *side == me.side
                        && *eid == me.eid
                    {
                        let t = (2 + c.counter_perm(me.side, me.eid, 0)).clamp(2, 6) as u8;
                        discover_gifted_tw(c, me.side, me.card, |d| d.tier == t);
                    }
                }),
                end_of_turn: Some(|c, me| {
                    c.counter_perm(me.side, me.eid, 1);
                }),
                listens: ev::SOLD,
                ..E
            },
        ),
        // 17. BG37_Giant_896 时空扭曲反射工程师 (T3 7/7)
        (
            "BG37_Giant_896",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast {
                        side,
                        card,
                        target,
                        tavern,
                        data,
                        opt,
                    } = e
                        && *side == me.side
                        && *tavern
                        && *target != 0
                    {
                        if let Some((s, pos)) = c.locate(*target)
                            && s == me.side
                            && pos > 0
                        {
                            let left = c.boards[s][pos - 1].eid;
                            if left != *target && c.counter_perm(me.side, me.eid, 0) == 0 {
                                c.counter_perm(me.side, me.eid, 1);
                                c.cast_spell(me.side, *card, *data, left, *opt);
                                c.counter_perm(me.side, me.eid, -1);
                            }
                        }
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // 18. BG37_Giant_897 时空扭曲提克特斯 (T5 6/8)
        (
            "BG37_Giant_897",
            Script {
                activate: Some((3, TargetSpec::None, |c, me, _| {
                    for _ in 0..me.g() {
                        super::darkmoon::discover_prize(c, me.side, me.card, 3);
                    }
                })),
                ..E
            },
        ),
        // 19. BG37_Giant_886 时空扭曲暴行祭礼 (T5 spell, Dark Gift)
        (
            "BG37_Giant_886",
            tsp(TargetSpec::FriendlyOrTavern, |c, me, t| {
                if let Some(m) = c.find_any(t) {
                    let card = m.card;
                    discover_gifted_tw(c, me.side, me.card, |d| d.cid == card);
                }
            }),
        ),
        // 20. BG37_Giant_889 时空扭曲故事 (T5 spell)
        (
            "BG37_Giant_889",
            tsp(TargetSpec::FriendlyOrTavern, |c, _, t| {
                for kw in super::BONUS_KWS {
                    c.give_kw(t, kw);
                }
            }),
        ),
        // 21. BG37_515 时空扭曲复制者 (T5 Aberration 12/4)
        (
            "BG37_515",
            Script {
                deathrattle: Some(|c, me| {
                    let mut discarded = 0;
                    for _ in 0..2 {
                        let hid = c
                            .player_ref(me.side)
                            .and_then(|p| p.hand.last().map(|h| h.hid));
                        if let Some(h) = hid {
                            if crate::recruit::discard_card(c, me.side, h).is_some() {
                                discarded += 1;
                            }
                        }
                    }
                    if discarded > 0 {
                        for _ in 0..me.g() {
                            let m = c.new_minion(me.side, me.card);
                            c.summon(me.side, me.pos, m);
                        }
                    }
                }),
                ..E
            },
        ),
        // 22. BG37_516 时空扭曲刀客 (T3 Pirate 6/5)
        (
            "BG37_516",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::CardAdded { side, .. } = e
                        && *side == me.side
                        && c.counter_perm(me.side, me.eid, 1) == 15
                    {
                        let g = me.g();
                        c.bump_player_stat(me.side, |st| {
                            st.spell_atk = st.spell_atk.saturating_add(5 * g);
                            st.spell_hp = st.spell_hp.saturating_add(5 * g);
                        });
                    }
                }),
                listens: ev::CARD_ADDED,
                ..E
            },
        ),
        // 23. BG37_Giant_825 时空扭曲盗墓贼 (T3 Undead 4/6)
        (
            "BG37_Giant_825",
            Script {
                activate: Some((0, TargetSpec::FriendlyOther, |c, me, t| {
                    if let Some(card) = c.minion(t).map(|m| m.card) {
                        c.destroy(t);
                        c.resolve_deaths();
                        let m = c.new_minion(me.side, card);
                        c.give_card(me.side, m.card);
                    }
                })),
                ..E
            },
        ),
        // 24. BG37_Giant_826 时空扭曲镜像法师 (T5 Undead 9/9)
        (
            "BG37_Giant_826",
            Script {
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    let cands: Vec<CardId> = c.boards[me.side]
                        .iter()
                        .filter(|m| m.alive() && !is_timewarped(m.card))
                        .map(|m| m.card)
                        .collect();
                    if !cands.is_empty() {
                        for _ in 0..me.g() {
                            let pick = cands[c.g.rng.below(cands.len())];
                            c.give_card(me.side, pick);
                        }
                    }
                })),
                ..E
            },
        ),
        // 25. BG37_Giant_822 时空扭曲梦魇 (T5 Undead 8/5)
        (
            "BG37_Giant_822",
            Script {
                deathrattle: Some(|c, me| {
                    let others = c.friendly_where(me.side, |m| {
                        m.eid != me.eid && m.is(Races::UNDEAD)
                    });
                    if !others.is_empty() {
                        for _ in 0..me.g() {
                            let t = others[c.g.rng.below(others.len())];
                            let m = c.new_minion(me.side, me.card);
                            if let Some((_, pos)) = c.locate(t) {
                                c.summon(me.side, pos, m);
                            }
                        }
                    }
                }),
                ..E
            },
        ),
        // 26. BG37_Giant_823 时空扭曲刃豹 (T5 Undead 10/7)
        (
            "BG37_Giant_823",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Died { side, card, .. } = e
                        && *side == me.side
                        && db().get(*card).mech.has(Mech::DEATHRATTLE)
                    {
                        let g = me.g();
                        c.bump_player_stat(me.side, |st| {
                            st.spell_atk = st.spell_atk.saturating_add(2 * g);
                        });
                    }
                }),
                listens: ev::DIED,
                ..E
            },
        ),
        // 27. BG37_Giant_880 时空扭曲招财小猪 (T3 spell)
        (
            "BG37_Giant_880",
            sp(|c, me, _| {
                let gold = 2 + (c.g.turn.saturating_sub(6) as i32);
                c.gain_gold(me.side, gold);
            }),
        ),
        // 28. BG37_Giant_899 时空扭曲米罗克 (T3 3/6)
        (
            "BG37_Giant_899",
            Script {
                activate: Some((2, TargetSpec::None, |c, me, _| {
                    let cands =
                        super::timewarp::discover_cards(c, me.side, false, 2, 3, true);
                    let opts: Vec<Item> = cands
                        .into_iter()
                        .map(|x| Item::Minion(c.new_minion(me.side, x)))
                        .collect();
                    c.offer_discover(me.side, me.card, opts);
                })),
                ..E
            },
        ),
        // 29. BG37_Giant_893 时空扭曲姆诺兹多 (T5 8/8)
        (
            "BG37_Giant_893",
            Script {
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    let cands =
                        super::timewarp::discover_cards(c, me.side, true, 2, 3, false);
                    let opts: Vec<Item> = cands
                        .into_iter()
                        .map(|x| {
                            if db().get(x).is_minion() {
                                Item::Minion(c.new_minion(me.side, x))
                            } else {
                                Item::spell(x)
                            }
                        })
                        .collect();
                    c.offer_discover(me.side, me.card, opts);
                })),
                ..E
            },
        ),
        // 30. BG37_Giant_811 时空扭曲坚忍野猪 (T5 Quilboar 6/13, Resilient)
        (
            "BG37_Giant_811",
            Script {
                innate: Kw::RESILIENT,
                on_event: Some(|c, me, e| {
                    if let Event::GemPlayed { side, target } = e
                        && *side == me.side
                        && c.counter_perm(me.side, me.eid, 1) <= 3 * me.g()
                    {
                        c.give_kw_temp(*target, Kw::RESILIENT);
                    }
                }),
                start_of_turn: Some(|c, me| {
                    let cur = c.counter_perm(me.side, me.eid, 0);
                    if cur != 0 {
                        c.counter_perm(me.side, me.eid, -cur);
                    }
                }),
                listens: ev::GEM_PLAYED,
                ..E
            },
        ),
        // 31. BG37_Giant_812 时空扭曲宝石走私商 (T5 Quilboar 6/6)
        (
            "BG37_Giant_812",
            Script {
                battlecry: Some(|c, me, _| {
                    let n = 2 * me.g();
                    for eid in c.friendly_where(me.side, |m| m.eid != me.eid) {
                        gems_on(c, me.side, eid, n);
                    }
                }),
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    let n = 2 * me.g();
                    for eid in c.friendly_where(me.side, |m| m.eid != me.eid) {
                        gems_on(c, me.side, eid, n);
                    }
                })),
                ..E
            },
        ),
        // 32. BG37_Giant_894 时空扭曲混编战团 (T5 5/5)
        (
            "BG37_Giant_894",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Played { side, .. } = e && *side == me.side {
                        c.counter_perm(me.side, me.eid, 1);
                    }
                }),
                deathrattle: Some(|c, me| {
                    let b = (2 + c.counter_perm(me.side, me.eid, 0)) * me.g();
                    for eid in c.friendly(me.side) {
                        c.buff_perm(me.side, eid, b, b);
                    }
                }),
                listens: ev::PLAYED,
                ..E
            },
        ),
        // 33. BG37_Giant_900 时空扭曲融合巨怪 (T5 ALL 8/8)
        (
            "BG37_Giant_900",
            Script {
                innate: Kw(Kw::DIVINE_SHIELD.0 | Kw::TAUNT.0 | Kw::WINDFURY.0 | Kw::VENOMOUS.0),
                deathrattle: Some(|c, me| {
                    summon_n(c, me, PLANT, 2, false);
                }),
                ..E
            },
        ),
        // 34. BG37_Giant_901 时空扭曲随从滚球 (T5 ALL 10/10)
        (
            "BG37_Giant_901",
            Script {
                activate: Some((3, TargetSpec::FriendlyOther, |c, me, t| {
                    if let Some((a, h)) = c.minion(me.eid).map(|m| (m.atk, m.max_hp)) {
                        let g = me.g();
                        c.buff(t, a * g, h * g);
                    }
                })),
                ..E
            },
        ),
        // 35. BG37_Giant_902 时空扭曲融合独行团 (T5 ALL 6/7)
        (
            "BG37_Giant_902",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::CardPlayed { side, card, .. } = e
                        && *side == me.side
                    {
                        let played_tier = db().get(*card).tier;
                        let b = 2 * me.g();
                        for eid in c.friendly_where(me.side, |m| db().get(m.card).tier >= played_tier)
                        {
                            c.buff(eid, b, b);
                        }
                    }
                }),
                listens: ev::CARD_PLAYED,
                ..E
            },
        ),
        // 36. BG37_Giant_910 时空扭曲福尔摩斯 (T3 4/4)
        (
            "BG37_Giant_910",
            Script {
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    let tier = c.tier(me.side);
                    for _ in 0..me.g() {
                        if let Some(id) = c.random_minion(|d| d.tier <= tier) {
                            c.give_card(me.side, id);
                        }
                    }
                })),
                ..E
            },
        ),
        // 37. BG37_Giant_911 时空扭曲深海融合怪 (T3 ALL 5/6)
        (
            "BG37_Giant_911",
            Script {
                activate: Some((1, TargetSpec::FriendlyOther, |c, me, t| {
                    if let Some(r) = c.minion(t).map(|m| m.races) {
                        let rr = target_type(c, r);
                        if !rr.is_none() {
                            c.discover_minion(me.side, me.card, 3, |d| d.races.intersects(rr));
                        }
                    }
                })),
                ..E
            },
        ),
        // 38. BG37_Giant_300 时空扭曲双头飞龙 (T3 Beast 6/4)
        (
            "BG37_Giant_300",
            Script {
                innate: Kw::TAUNT,
                deathrattle: Some(|c, me| {
                    let adj = c.neighbors(me.eid);
                    for _ in 0..me.g() {
                        for eid in &adj {
                            c.trigger_battlecry_ext(me.side, *eid);
                        }
                    }
                }),
                ..E
            },
        ),
        // 39. BG37_Giant_301 时空扭曲水果商贩 (T3 Beast 6/6)
        (
            "BG37_Giant_301",
            Script {
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    for _ in 0..(3 * me.g()) {
                        c.give_card(me.side, cid(BANANA));
                    }
                })),
                ..E
            },
        ),
        // 40. BG37_Giant_302 时空扭曲巨狼幼崽 (T3 Beast 8/5)
        (
            "BG37_Giant_302",
            Script {
                deathrattle: Some(|c, me| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(GOLDRINN_BLESSING));
                    }
                }),
                ..E
            },
        ),
        // 41. BG37_Giant_303 时空扭曲啮笼鼠 (T5 Beast 3/12)
        (
            "BG37_Giant_303",
            Script {
                avenge: Some((3, 3, |c, me| {
                    for _ in 0..me.g() {
                        c.cast_spell(me.side, cid(GOLDRINN_BLESSING), 0, 0, 0);
                    }
                })),
                ..E
            },
        ),
        // 42. BG37_Giant_520 时空扭曲通灵师 (T3 Aberration 4/2)
        (
            "BG37_Giant_520",
            Script {
                innate: Kw::REBORN,
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    let hid = c.player_ref(me.side).and_then(|p| p.hand.first().map(|h| h.hid));
                    if let Some(h) = hid
                        && crate::recruit::discard_card(c, me.side, h).is_some()
                    {
                        if let Some(t) = c
                            .friendly_where(me.side, |m| m.is(Races::ABERRATION))
                            .into_iter()
                            .next()
                        {
                            c.give_kw(t, Kw::REBORN);
                        }
                    }
                })),
                ..E
            },
        ),
        // 43. BG37_Giant_521 时空扭曲士兵 (T3 Aberration 5/7)
        (
            "BG37_Giant_521",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, target, .. } = e
                        && *side == me.side
                        && *target == me.eid
                    {
                        let g = me.g();
                        buff_deity(c, me.side, 2 * g, 2 * g);
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // 44. BG37_Giant_522 时空扭曲摧心怪 (T3 Aberration 3/5)
        (
            "BG37_Giant_522",
            Script {
                activate: Some((1, TargetSpec::None, |c, me, _| {
                    let tier = c.tier(me.side);
                    for _ in 0..(3 * me.g()) {
                        if let Some(s) = c.random_spell(|d| d.tier <= tier) {
                            c.give_card(me.side, s);
                        }
                    }
                })),
                ..E
            },
        ),
        // 45. BG37_Giant_523 时空扭曲公爵 (T3 Aberration 3/3)
        (
            "BG37_Giant_523",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Discarded { side, .. } = e && *side == me.side {
                        let b = 3 * me.g();
                        c.buff(me.eid, b, b);
                    }
                }),
                listens: ev::DISCARDED,
                ..E
            },
        ),
        // 46. BG37_Giant_524 时空扭曲腐质 (T3 Aberration 3/4)
        (
            "BG37_Giant_524",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, target, .. } = e
                        && *side == me.side
                        && *target == me.eid
                        && c.counter_perm(me.side, me.eid, 1) <= 2 * me.g()
                    {
                        c.give_card(me.side, cid(GROWING_OOZE));
                    }
                }),
                start_of_turn: Some(|c, me| {
                    let cur = c.counter_perm(me.side, me.eid, 0);
                    if cur != 0 {
                        c.counter_perm(me.side, me.eid, -cur);
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // 47. BG37_Giant_525 时空扭曲增生体 (T3 Aberration 2/8)
        (
            "BG37_Giant_525",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Discarded { side, card } = e && *side == me.side {
                        let d = db().get(*card);
                        if d.is_minion() {
                            let g = me.g();
                            c.buff(me.eid, d.atk * g, d.hp * g);
                            give_bonus_mask(c, me.eid, d.kw);
                        }
                    }
                }),
                listens: ev::DISCARDED,
                ..E
            },
        ),
        // 48. BG37_Giant_170 时空扭曲清理机器人 (T3 Mech 6/8)
        (
            "BG37_Giant_170",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Sold {
                        side,
                        eid,
                        atk,
                        hp,
                        ..
                    } = e
                        && *side == me.side
                        && *eid == me.eid
                    {
                        for _ in 0..(2 * me.g()) {
                            let mut sat = c.new_minion(me.side, cid(SATELLITE));
                            sat.atk = *atk;
                            sat.hp = *hp;
                            sat.max_hp = *hp;
                            c.add_to_hand(me.side, Item::Minion(sat));
                        }
                    }
                }),
                listens: ev::SOLD,
                ..E
            },
        ),
        // 49. BG37_Giant_230 时空扭曲爆破手 (T3 Pirate 5/4)
        (
            "BG37_Giant_230",
            Script {
                battlecry: Some(|c, me, _| lockbox_or_hasten(c, me.side, me.g())),
                deathrattle: Some(|c, me| lockbox_or_hasten(c, me.side, me.g())),
                rally: Some(|c, me, _| lockbox_or_hasten(c, me.side, me.g())),
                ..E
            },
        ),
        // 50. BG37_Giant_526 时空扭曲克熙尔 (T5 Aberration 7/8)
        (
            "BG37_Giant_526",
            Script {
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    let mut n = 0;
                    loop {
                        let hid = c.player_ref(me.side).and_then(|p| p.hand.first().map(|h| h.hid));
                        let Some(h) = hid else { break };
                        if crate::recruit::discard_card(c, me.side, h).is_some() {
                            n += 1;
                        } else {
                            break;
                        }
                    }
                    if n > 0 {
                        let b = 3 * n * me.g();
                        for eid in c.friendly(me.side) {
                            c.buff(eid, b, b);
                        }
                    }
                })),
                ..E
            },
        ),
        // 51. BG37_Giant_528 时空扭曲转化者 (T5 Aberration 8/6)
        (
            "BG37_Giant_528",
            Script {
                deathrattle: Some(|c, me| {
                    let disc = c
                        .player_ref(me.side)
                        .map(|p| p.stats.cards_discarded)
                        .unwrap_or(0);
                    let b = (3 + disc) * me.g();
                    buff_deity(c, me.side, b, b);
                }),
                ..E
            },
        ),
        // 52. BG37_Giant_529 时空扭曲虚空祭神师 (T5 Aberration 4/8)
        (
            "BG37_Giant_529",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Discarded { side, card } = e
                        && *side == me.side
                        && c.counter_perm(me.side, me.eid, 1) <= 3 * me.g()
                    {
                        c.give_card(me.side, *card);
                    }
                }),
                start_of_turn: Some(|c, me| {
                    let cur = c.counter_perm(me.side, me.eid, 0);
                    if cur != 0 {
                        c.counter_perm(me.side, me.eid, -cur);
                    }
                }),
                listens: ev::DISCARDED,
                ..E
            },
        ),
        // 53. BG37_Giant_531 时空扭曲恩佐斯的子嗣 (T5 Aberration 8/8)
        (
            "BG37_Giant_531",
            Script {
                deathrattle: Some(|c, me| {
                    let atk = c.minion(me.eid).map(|m| m.atk.max(0)).unwrap_or(0);
                    if atk > 0 {
                        buff_deity(c, me.side, atk * me.g(), 0);
                    }
                }),
                ..E
            },
        ),
        // 54. BG37_Giant_532 时空扭曲青铜门卫 (T5 Mech 1/20, Magnetic + Resilient)
        (
            "BG37_Giant_532",
            Script {
                innate: Kw(Kw::MAGNETIC.0 | Kw::RESILIENT.0),
                ..E
            },
        ),
        // 55. BG37_Giant_533 时空扭曲废铁残械 (T5 Mech 6/8)
        (
            "BG37_Giant_533",
            Script {
                activate: Some((2, TargetSpec::None, |c, me, _| {
                    give_magnetic_mech(c, me.side, 3 * me.g());
                })),
                ..E
            },
        ),
        // 56. BG37_Giant_171 时空扭曲圣洁庇护机 (T5 Mech 7/4)
        (
            "BG37_Giant_171",
            Script {
                end_of_turn: Some(|c, me| {
                    let n = c
                        .boards[me.side]
                        .iter()
                        .filter(|m| m.alive() && m.has(Kw::DIVINE_SHIELD))
                        .count()
                        .max(1) as i32;
                    for _ in 0..(n * me.g()) {
                        c.cast_spell(me.side, cid(SANCTIFY), 0, 0, 0);
                    }
                }),
                ..E
            },
        ),
        // 57. BG37_Giant_172 时空扭曲泡泡机器人 (T5 Mech 3/8)
        (
            "BG37_Giant_172",
            Script {
                start_of_combat: Some(|c, me| {
                    let adj = c.neighbors(me.eid);
                    for eid in adj {
                        if let Some(m) = c.minion_mut(eid) {
                            if !m.has(Kw::DIVINE_SHIELD) {
                                m.give(Kw::DIVINE_SHIELD);
                            } else {
                                c.buff(eid, 0, 8 * me.g());
                            }
                        }
                    }
                }),
                ..E
            },
        ),
        // 58. BG37_Giant_231 时空扭曲前台礼宾 (T5 Pirate 5/7)
        (
            "BG37_Giant_231",
            Script {
                start_of_turn: Some(|c, me| {
                    let g = me.g();
                    if let Some(p) = c.player(me.side) {
                        for s in p.shop.iter_mut() {
                            let d = db().get(s.item.card());
                            if d.kind == crate::cards::CardKind::TavernSpell {
                                let cur = s.price.unwrap_or(d.cost);
                                s.price = Some((cur - g).max(0));
                            }
                        }
                    }
                }),
                ..E
            },
        ),
        // 59. BG37_Giant_232 时空扭曲投递员 (T5 Pirate 4/9)
        (
            "BG37_Giant_232",
            Script {
                activate: Some((2, TargetSpec::None, |c, me, _| {
                    let cands: Vec<CardId> = c
                        .g
                        .universe
                        .iter()
                        .copied()
                        .filter(|x| db().get(*x).tier == 4)
                        .collect();
                    let opts: Vec<Item> = c
                        .weighted_distinct(cands.into_iter().map(|x| (x, 1)).collect(), 3)
                        .into_iter()
                        .map(|x| {
                            let mut m = c.new_minion(me.side, x);
                            make_golden(&mut m);
                            Item::Minion(m)
                        })
                        .collect();
                    c.offer_discover(me.side, me.card, opts);
                })),
                ..E
            },
        ),
        // 60. BG37_Giant_233 时空扭曲失落之城掠夺者 (T5 Pirate 6/10)
        (
            "BG37_Giant_233",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Refreshed { side, .. } = e && *side == me.side {
                        let bounties = BOUNTIES;
                        if let Some(p) = c.player(me.side) {
                            let mut ids: Vec<usize> = p
                                .shop
                                .iter()
                                .enumerate()
                                .filter(|(_, s)| {
                                    let d = db().get(s.item.card());
                                    d.is_minion() && d.tier <= 2
                                })
                                .map(|(i, _)| i)
                                .collect();
                            for idx in ids.drain(..) {
                                let b = bounties[c.g.rng.below(bounties.len())];
                                if let Some(p2) = c.player(me.side) {
                                    p2.shop[idx].item = Item::spell(cid(b));
                                }
                            }
                        }
                    }
                }),
                listens: ev::REFRESHED,
                ..E
            },
        ),
        // 61. BG37_Giant_534 时空扭曲苟拉斯之眼 (T5 Aberration 1/1)
        (
            "BG37_Giant_534",
            Script {
                start_of_combat: Some(|c, me| {
                    let (da, dh) = c
                        .player_ref(me.side)
                        .and_then(|p| p.deity.as_ref().map(|d| (d.atk, d.hp)))
                        .unwrap_or((0, 0));
                    if da > 0 || dh > 0 {
                        let g = me.g();
                        c.buff(me.eid, da * g, dh * g);
                    }
                }),
                ..E
            },
        ),
        // 62. BG37_Giant_535 时空扭曲甜食狂 (T5 Aberration 8/3)
        (
            "BG37_Giant_535",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(CORRUPTED_COIN));
                    }
                }),
                deathrattle: Some(|c, me| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(CORRUPTED_COIN));
                    }
                }),
                ..E
            },
        ),
        // 63. BG37_Giant_887 时空扭曲智慧之球 (T5 spell)
        (
            "BG37_Giant_887",
            sp(|c, me, _| {
                c.refresh_shop(me.side);
                if let Some(p) = c.player(me.side) {
                    for s in p.shop.iter_mut() {
                        if let Some(m) = s.item.as_minion_mut() {
                            m.atk += 4;
                            m.hp += 4;
                            m.max_hp += 4;
                        }
                    }
                }
            }),
        ),
        // 64. BG37_Giant_805 时空扭曲真菌学家 (T3 Murloc 5/7)
        (
            "BG37_Giant_805",
            Script {
                activate: Some((2, TargetSpec::None, |c, me, _| {
                    let tier = c.tier(me.side);
                    for _ in 0..me.g() {
                        if let Some(s) = c.random_spell(|d| d.tier <= tier) {
                            c.give_card(me.side, s);
                        }
                    }
                })),
                ..E
            },
        ),
        // 65. BG37_Giant_304 时空扭曲实验室助理 (T3 Demon 5/6)
        (
            "BG37_Giant_304",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        add_shop_card(c, me.side, cid(FODDER));
                    }
                }),
                rally: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        add_shop_card(c, me.side, cid(FODDER));
                    }
                }),
                ..E
            },
        ),
        // 66. BG37_Giant_400 时空扭曲越时坐骑 (T5 Dragon 5/7)
        (
            "BG37_Giant_400",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(DRAGONSTORM));
                    }
                }),
                deathrattle: Some(|c, me| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(DRAGONSTORM));
                    }
                }),
                rally: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(DRAGONSTORM));
                    }
                }),
                ..E
            },
        ),
        // 67. BG37_Giant_401 时空扭曲高效机师 (T5 Dragon 8/10)
        (
            "BG37_Giant_401",
            Script {
                activate: Some((3, TargetSpec::None, |c, me, _| {
                    c.run_board_hook(me.side, |s| s.end_of_turn, me.g().max(0) as u32, "end of turn");
                })),
                ..E
            },
        ),
        // 68. BG37_Giant_402 时空扭曲未来的斗士 (T5 Dragon 6/6)
        (
            "BG37_Giant_402",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Refreshed { side, .. } = e && *side == me.side {
                        let g = me.g();
                        if let Some(p) = c.player(me.side) {
                            for s in p.shop.iter_mut() {
                                if db().get(s.item.card()).mech.has(Mech::BATTLECRY) {
                                    let cur = s.price.unwrap_or(3);
                                    s.price = Some((cur - g).max(0));
                                }
                            }
                        }
                    }
                }),
                start_of_turn: Some(|c, me| {
                    let g = me.g();
                    if let Some(p) = c.player(me.side) {
                        for s in p.shop.iter_mut() {
                            if db().get(s.item.card()).mech.has(Mech::BATTLECRY) {
                                let cur = s.price.unwrap_or(3);
                                s.price = Some((cur - g).max(0));
                            }
                        }
                    }
                }),
                listens: ev::REFRESHED,
                ..E
            },
        ),
        // 69. BG37_Giant_500 时空扭曲哈霍兰 (T5 Beast 8/9)
        (
            "BG37_Giant_500",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Played { side, eid, .. } = e
                        && *side == me.side
                        && *eid != me.eid
                    {
                        for _ in 0..me.g() {
                            c.trigger_deathrattles(me.side, *eid);
                            c.trigger_rally(me.side, *eid, 0);
                        }
                    }
                }),
                listens: ev::PLAYED,
                ..E
            },
        ),
        // 70. BG37_Giant_502 时空扭曲摇滚堕落者 (T5 Demon 10/12, Resilient)
        (
            "BG37_Giant_502",
            Script {
                innate: Kw::RESILIENT,
                activate: Some((1, TargetSpec::FriendlyRaceOther(Races::DEMON), |c, me, t| {
                    c.buff(t, 0, 30 * me.g());
                    c.give_kw(t, Kw::RESILIENT);
                })),
                ..E
            },
        ),
        // 71. BG37_Giant_503 时空扭曲恐惧卫士 (T5 Demon 7/8)
        (
            "BG37_Giant_503",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, tavern, .. } = e
                        && *side == me.side
                        && *tavern
                    {
                        for _ in 0..(2 * me.g()) {
                            add_shop_card(c, me.side, cid(FODDER));
                        }
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // 72. BG37_Giant_305 时空扭曲挑食魔犬 (T3 Demon 3/3)
        (
            "BG37_Giant_305",
            Script {
                activate: Some((0, TargetSpec::Tavern, |c, me, t| {
                    if let Some(kw) = c.consume(me.side, me.eid, t, me.g()) {
                        give_bonus_mask(c, me.eid, kw);
                    }
                })),
                ..E
            },
        ),
        // 73. BG37_Giant_306 时空扭曲混响幼龙 (T3 Dragon 4/4)
        (
            "BG37_Giant_306",
            Script {
                activate: Some((0, TargetSpec::FriendlyOther, |c, me, t| {
                    for _ in 0..me.g() {
                        c.cast_spell(me.side, cid(ECHOING_ROAR), 0, me.eid, 0);
                        c.cast_spell(me.side, cid(ECHOING_ROAR), 0, t, 0);
                    }
                })),
                ..E
            },
        ),
        // 74. BG37_Giant_307 时空扭曲暮光截击飞龙 (T3 Dragon 6/8)
        (
            "BG37_Giant_307",
            Script {
                end_of_turn: Some(|c, me| {
                    for _ in 0..me.g() {
                        let pick =
                            super::CHROMADRAKES[c.g.rng.below(super::CHROMADRAKES.len())];
                        if let Some(hid) = c.give_card(me.side, cid(pick)) {
                            let _ = hid;
                            c.buff(me.eid, 2, 2);
                        }
                    }
                }),
                ..E
            },
        ),
    ]
}
