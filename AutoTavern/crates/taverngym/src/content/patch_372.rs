//! Patch 37.2.2 (Season 15: Warped Empire) Phase B1 spotlight minions & Dark Gift Timewarp spells.

use super::gifts::{gifted_options, window_gifts};
use super::*;

const INVOCATIONS: [&str; 4] = ["BG37_891", "BG37_892", "BG37_893", "BG37_890"];
const BANANA: &str = "BG28_897";
const UNHOLY_RITUAL: &str = "BG37_900";
const GOLDRINN_BLESSING: &str = "BG37_320";
const COMMAND_ELEMENTS: &str = "BG37_894";
const DRAGONSTORM: &str = "BG37_311";
const SANCTUM: &str = "BG33_817";

fn random_invocation(c: &mut Ctx, me: Me) {
    let pick = INVOCATIONS[c.g.rng.below(INVOCATIONS.len())];
    c.give_card(me.side, cid(pick));
}

fn discover_gifted_filtered(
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

pub fn scripts() -> Vec<(&'static str, Script)> {
    vec![
        // --- Highlighted Dark Gift Timewarp spells ---
        // BG37_Giant_885 时空扭曲梦魇供能 (T5, 1 Chronum): Discover two Tier 6 minions with Dark Gifts.
        (
            "BG37_Giant_885",
            Script {
                spell: Some(|c, me, _| {
                    for _ in 0..2 {
                        discover_gifted_filtered(c, me.side, me.card, |d| d.tier == 6);
                    }
                }),
                ..E
            },
        ),
        // BG37_Giant_882 时空扭曲位面望远镜 (T3, 2 Chronum): Discover a minion of your most common type with a Dark Gift.
        (
            "BG37_Giant_882",
            Script {
                spell: Some(|c, me, _| {
                    let r = most_common_race(c, me.side);
                    discover_gifted_filtered(c, me.side, me.card, |d| {
                        r.is_none() || d.races.intersects(r)
                    });
                }),
                ..E
            },
        ),
        // --- Highlighted Season 15 spotlight & Resilient demons ---
        // BG37_173 电涌圣洁庇护机 (T6 Mech 4/8): Divine Shield. After you cast a spell on this, cast Sanctify.
        (
            "BG37_173",
            Script {
                innate: Kw::DIVINE_SHIELD,
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast {
                        side,
                        card,
                        target,
                        ..
                    } = e
                        && *side == me.side
                        && *target == me.eid
                        && *card != cid(SANCTUM)
                    {
                        for _ in 0..me.g() {
                            c.cast_spell(me.side, cid(SANCTUM), 0, 0, 0);
                        }
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // BG37_005 强韧地狱犬 (T2 Demon 2/4): Resilient.
        (
            "BG37_005",
            Script {
                innate: Kw::RESILIENT,
                ..E
            },
        ),
        // BG37_008 小鬼大帝 (T3 Demon 3/5): Taunt, Resilient. Mission: attacked 5 times -> random Golden Demon.
        (
            "BG37_008",
            Script {
                innate: Kw(Kw::TAUNT.0 | Kw::RESILIENT.0),
                on_event: Some(|c, me, e| {
                    if let Event::Attacks { defender, .. } = e
                        && *defender == me.eid
                    {
                        let n = c.counter_perm(me.side, me.eid, 1);
                        if n == 5
                            && let Some(d_id) = c.random_minion(|d| d.races.intersects(Races::DEMON))
                        {
                            c.give_card(me.side, db().golden_of(d_id));
                        }
                    }
                }),
                listens: ev::ATTACKS,
                ..E
            },
        ),
        // BG37_006 散漫的睡魔 (T5 Demon 6/5): Resilient. Whenever this is attacked, get a random Tavern spell.
        (
            "BG37_006",
            Script {
                innate: Kw::RESILIENT,
                on_event: Some(|c, me, e| {
                    if let Event::Attacks { defender, .. } = e
                        && *defender == me.eid
                    {
                        let tier = c.tier(me.side);
                        for _ in 0..me.g() {
                            if let Some(s) = c.random_spell(|d| d.tier <= tier) {
                                c.give_card(me.side, s);
                            }
                        }
                    }
                }),
                listens: ev::ATTACKS,
                ..E
            },
        ),
        // --- Tier 1-2 Season 15 cards ---
        // BG28_590 翡翠始祖雏龙 (T1 Dragon 0/3): End of turn, gain +1/+1.
        (
            "BG28_590",
            Script {
                end_of_turn: Some(|c, me| {
                    let g = me.g();
                    c.buff(me.eid, g, g);
                }),
                ..E
            },
        ),
        // BG37_238 廉价船员 (T1 Pirate 2/2): Taunt.
        (
            "BG37_238",
            Script {
                innate: Kw::TAUNT,
                ..E
            },
        ),
        // BG37_400 聚集的奴隶主 (T1 Neutral 2/3): Mission: fill your board -> give minions +2/+1 permanently.
        (
            "BG37_400",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Summoned { side, .. } | Event::Played { side, .. } = e
                        && *side == me.side
                        && c.boards[me.side].len() >= c.g.cfg.board_size
                        && c.counter_perm(me.side, me.eid, 0) == 0
                    {
                        c.counter_perm(me.side, me.eid, 1);
                        let g = me.g();
                        for eid in c.friendly(me.side) {
                            c.buff(eid, 2 * g, g);
                        }
                    }
                }),
                listens: ev::SUMMONED | ev::PLAYED,
                ..E
            },
        ),
        // BG37_001 着魔的工匠 (T2 Neutral 3/3): Mission: buy 5 cards -> Discover a Tier 4 minion.
        (
            "BG37_001",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Bought { side, .. } = e
                        && *side == me.side
                    {
                        let n = c.counter_perm(me.side, me.eid, 1);
                        if n == 5 {
                            c.discover_minion(me.side, me.card, 3, |d| d.tier == 4);
                        }
                    }
                }),
                listens: ev::BOUGHT,
                ..E
            },
        ),
        // BG37_041 巡逻石像鬼 (T2 Undead 3/3): Battlecry: get Unholy Ritual.
        (
            "BG37_041",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(UNHOLY_RITUAL));
                    }
                }),
                ..E
            },
        ),
        // BG37_325 年轻的穆克拉 (T2 Beast 1/1): Battlecry: get 2 Tavern Dish Bananas.
        (
            "BG37_325",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..(2 * me.g()) {
                        c.give_card(me.side, cid(BANANA));
                    }
                }),
                ..E
            },
        ),
        // --- Tier 3-6 synergy & Invocation / Goldrinn / Ritual / Dragonstorm ---
        // BG37_015 海啸冲浪者 (T3 Elemental 3/3): EOT get a random Elemental Invocation.
        (
            "BG37_015",
            Script {
                end_of_turn: Some(|c, me| {
                    for _ in 0..me.g() {
                        random_invocation(c, me);
                    }
                }),
                ..E
            },
        ),
        // BG37_322 巨狼幼崽 (T3 Beast 4/5): Battlecry: get Goldrinn's Blessing.
        (
            "BG37_322",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(GOLDRINN_BLESSING));
                    }
                }),
                ..E
            },
        ),
        // BG37_326 飞猴 (T3 Beast 4/4): Deathrattle: get 2 Tavern Dish Bananas.
        (
            "BG37_326",
            Script {
                deathrattle: Some(|c, me| {
                    for _ in 0..(2 * me.g()) {
                        c.give_card(me.side, cid(BANANA));
                    }
                }),
                ..E
            },
        ),
        // BG37_016 热火舞者 (T4 Elemental 4/4): Battlecry & Deathrattle: random Elemental Invocation.
        (
            "BG37_016",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        random_invocation(c, me);
                    }
                }),
                deathrattle: Some(|c, me| {
                    for _ in 0..me.g() {
                        random_invocation(c, me);
                    }
                }),
                ..E
            },
        ),
        // BG37_871 惊悚管理员 (T4 Undead 5/4): Activate(1): cast Unholy Ritual on another Undead.
        (
            "BG37_871",
            Script {
                activate: Some((1, TargetSpec::FriendlyRace(Races::UNDEAD), |c, me, t| {
                    if t != me.eid {
                        for _ in 0..me.g() {
                            c.cast_spell(me.side, cid(UNHOLY_RITUAL), 0, t, 0);
                        }
                    }
                })),
                ..E
            },
        ),
        // BG37_054 复仇的布道者 (T4 Aberration 2/7): Avenge(3): give your Deity +7/+7.
        (
            "BG37_054",
            Script {
                avenge: Some((3, 3, |c, me| {
                    let g = me.g();
                    buff_deity(c, me.side, 7 * g, 7 * g);
                })),
                ..E
            },
        ),
        // BG37_013 雷霆骑士 (T5 Elemental 5/5): When you sell this, get Command the Elements.
        (
            "BG37_013",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Sold { side, eid, .. } = e
                        && *side == me.side
                        && *eid == me.eid
                    {
                        for _ in 0..me.g() {
                            c.give_card(me.side, cid(COMMAND_ELEMENTS));
                        }
                    }
                }),
                listens: ev::SOLD,
                ..E
            },
        ),
        // BG37_323 蛙鸣魔法师 (T5 Beast 3/9): Avenge(3): your Tavern spells give an extra +2/+1 this game.
        (
            "BG37_323",
            Script {
                avenge: Some((3, 3, |c, me| {
                    let g = me.g();
                    if let Some(p) = c.player(me.side) {
                        p.stats.spell_atk = p.stats.spell_atk.saturating_add(2 * g);
                        p.stats.spell_hp = p.stats.spell_hp.saturating_add(g);
                    }
                })),
                ..E
            },
        ),
        // BG37_876 被缚的影魔 (T5 Undead 4/8): Whenever a friendly Deathrattle minion dies, Undead +3 Atk this game.
        (
            "BG37_876",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Died { side, card, .. } = e
                        && *side == me.side
                        && db().get(*card).mech.has(Mech::DEATHRATTLE)
                    {
                        let g = me.g();
                        c.bump_player_stat(me.side, |st| {
                            st.undead_atk = st.undead_atk.saturating_add(3 * g);
                        });
                    }
                }),
                listens: ev::DIED,
                ..E
            },
        ),
        // BG37_182 防御机械体 (T5 Mech 3/10): Taunt. Whenever attacked, give a different friendly minion Divine Shield.
        (
            "BG37_182",
            Script {
                innate: Kw::TAUNT,
                on_event: Some(|c, me, e| {
                    if let Event::Attacks { defender, .. } = e
                        && *defender == me.eid
                    {
                        for _ in 0..me.g() {
                            let cands = c.friendly_where(me.side, |m| {
                                m.eid != me.eid && !m.has(Kw::DIVINE_SHIELD)
                            });
                            if !cands.is_empty() {
                                let t = cands[c.g.rng.below(cands.len())];
                                c.give_kw(t, Kw::DIVINE_SHIELD);
                            }
                        }
                    }
                }),
                listens: ev::ATTACKS,
                ..E
            },
        ),
        // BG37_318 多面乐师 (T5 Neutral 8/6): EOT give one friendly minion of each type +4/+3 and improve.
        (
            "BG37_318",
            Script {
                end_of_turn: Some(|c, me| {
                    let bonus = c.counter_perm(me.side, me.eid, 1) - 1;
                    let g = me.g();
                    let atk = (4 + bonus) * g;
                    let hp = (3 + bonus) * g;
                    let mut seen = Races::NONE;
                    for eid in c.friendly(me.side) {
                        if let Some(m) = c.minion(eid)
                            && !m.races.is_none()
                            && !seen.contains(m.races)
                        {
                            seen = seen.union(m.races);
                            c.buff(eid, atk, hp);
                        }
                    }
                }),
                ..E
            },
        ),
        // BG37_033 自由斗士 (T5 Pirate 6/6): Whenever you buy a card costing 2 or less, give Pirates +5/+5.
        (
            "BG37_033",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Bought { side, price, .. } = e
                        && *side == me.side
                        && *price <= 2
                    {
                        let g = me.g();
                        for eid in c.friendly_where(me.side, |m| m.is(Races::PIRATE)) {
                            c.buff(eid, 5 * g, 5 * g);
                        }
                    }
                }),
                listens: ev::BOUGHT,
                ..E
            },
        ),
        // BG37_014 裂地元素 (T6 Elemental 9/3): Deathrattle: give your Elementals +3/+2 (improved by Elementals played).
        (
            "BG37_014",
            Script {
                deathrattle: Some(|c, me| {
                    let played = c
                        .player_ref(me.side)
                        .map(|p| p.stats.elementals_played)
                        .unwrap_or(0);
                    let g = me.g();
                    let atk = (3 + played) * g;
                    let hp = (2 + played) * g;
                    for eid in c.friendly_where(me.side, |m| m.is(Races::ELEMENTAL)) {
                        c.buff(eid, atk, hp);
                    }
                }),
                ..E
            },
        ),
        // BG37_178 明光生成机 (T6 Mech 6/6): After a friendly minion loses Divine Shield, Tavern spells +2 Atk this game.
        (
            "BG37_178",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::ShieldLost { side, .. } = e
                        && *side == me.side
                    {
                        let g = me.g();
                        if let Some(p) = c.player(me.side) {
                            p.stats.spell_atk = p.stats.spell_atk.saturating_add(2 * g);
                        }
                    }
                }),
                listens: ev::SHIELD_LOST,
                ..E
            },
        ),
        // BG37_328 年迈的枭兽 (T6 Beast 12/8): Whenever you cast a spell on this, Beasts +3/+3 this game.
        (
            "BG37_328",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, target, .. } = e
                        && *side == me.side
                        && *target == me.eid
                    {
                        let g = me.g();
                        c.bump_player_stat(me.side, |st| {
                            st.beast_atk = st.beast_atk.saturating_add(3 * g);
                            st.beast_hp = st.beast_hp.saturating_add(3 * g);
                        });
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // BG37_011 鳞甲龙君 (T6 Dragon 5/7): Activate(2): cast Dragonstorm.
        (
            "BG37_011",
            Script {
                activate: Some((2, TargetSpec::None, |c, me, _| {
                    for _ in 0..me.g() {
                        c.cast_spell(me.side, cid(DRAGONSTORM), 0, 0, 0);
                    }
                })),
                ..E
            },
        ),
    ]
}
