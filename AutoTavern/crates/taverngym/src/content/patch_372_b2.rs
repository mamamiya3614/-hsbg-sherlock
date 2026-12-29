//! Patch 37.2.2 (Season 15: Warped Empire) Phase B2 — remaining 41 new minions.

use super::*;

const BOUNTIES: [&str; 5] = ["BG33_811", "BG33_812", "BG33_813", "BG33_814", "BG33_815"];
const ECHOING_ROAR: &str = "BG28_814";
const GOLDRINN_BLESSING: &str = "BG37_320";
const ASTRAL_AUTOMATON: &str = "BG_TTN_401";
const SURPRISE_ELEM: &str = "BG26_175";
const BRANN_BLESSING: &str = "BGS_Treasures_030";
const TENTACLE: &str = "BGFYM_002t";
const APE: &str = "BG37_330t";
const GROWING_OOZE: &str = "BG36_305";

fn discount_tavern_random(c: &mut Ctx, side: Side, n: usize) {
    let mut ids: Vec<EntityId> = if let Some(p) = c.player_ref(side) {
        p.shop
            .iter()
            .filter(|s| s.price.unwrap_or(3) > 0)
            .map(|s| s.sid)
            .collect()
    } else {
        return;
    };
    c.g.rng.shuffle(&mut ids);
    let take = ids.into_iter().take(n).collect::<Vec<_>>();
    if let Some(p) = c.player(side) {
        for s in p.shop.iter_mut() {
            if take.contains(&s.sid) {
                let cur = s.price.unwrap_or(3);
                if cur > 0 {
                    s.price = Some((cur - 1).max(0));
                }
            }
        }
    }
}

fn give_random_bonus_kw_temp(c: &mut Ctx, eid: EntityId) {
    let pool: Vec<Kw> = Kw::BONUS.into_iter().collect();
    let Some(m) = c.find_any(eid) else { return };
    let missing: Vec<Kw> = pool.into_iter().filter(|k| !m.has(*k)).collect();
    let pick = if !missing.is_empty() {
        missing[c.g.rng.below(missing.len())]
    } else {
        Kw::BONUS[c.g.rng.below(Kw::BONUS.len())]
    };
    c.give_kw_temp(eid, pick);
}

fn discard_one_hand(c: &mut Ctx, side: Side) -> bool {
    let hids: Vec<EntityId> = c
        .player_ref(side)
        .map(|p| p.hand.iter().map(|h| h.hid).collect())
        .unwrap_or_default();
    if hids.is_empty() {
        return false;
    }
    let hid = hids[c.g.rng.below(hids.len())];
    crate::recruit::discard_card(c, side, hid).is_some()
}

pub fn scripts() -> Vec<(&'static str, Script)> {
    vec![
        // --- Tier 2 ---
        // BG37_009 未来的斗士 (T2 Dragon 2/2): EOT & on refresh reduce cost of Battlecry minions in Tavern.
        (
            "BG37_009",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Refreshed { side, .. } = e && *side == me.side {
                        let g = me.g();
                        if let Some(p) = c.player(me.side) {
                            for s in p.shop.iter_mut() {
                                let cur = s.price.unwrap_or(3);
                                if cur > 0 && db().get(s.item.card()).mech.has(Mech::BATTLECRY) {
                                    s.price = Some((cur - g).max(0));
                                }
                            }
                        }
                    }
                }),
                end_of_turn: Some(|c, me| {
                    let g = me.g();
                    if let Some(p) = c.player(me.side) {
                        let mut left = g;
                        for s in p.shop.iter_mut() {
                            if left <= 0 {
                                break;
                            }
                            let cur = s.price.unwrap_or(3);
                            if cur > 0 && db().get(s.item.card()).mech.has(Mech::BATTLECRY) {
                                s.price = Some((cur - 1).max(0));
                                left -= 1;
                            }
                        }
                    }
                }),
                listens: ev::REFRESHED,
                ..E
            },
        ),
        // BG37_031 恶意砍价者 (T2 Pirate 3/4): Start of turn, reduce cost of 2 random Tavern cards by 1.
        (
            "BG37_031",
            Script {
                start_of_turn: Some(|c, me| {
                    discount_tavern_random(c, me.side, (2 * me.g()) as usize);
                }),
                ..E
            },
        ),
        // BG37_314 豪壮的火炮手 (T2 Pirate 1/7): Mission: EOT with >=6 Atk -> +1 max Gold.
        (
            "BG37_314",
            Script {
                end_of_turn: Some(|c, me| {
                    if c.counter_perm(me.side, me.eid, 0) == 0
                        && c.minion(me.eid).is_some_and(|m| m.atk >= 6)
                    {
                        c.counter_perm(me.side, me.eid, 1);
                        c.add_max_gold(me.side, me.g());
                    }
                }),
                ..E
            },
        ),
        // --- Tier 3 ---
        // BG37_037 顽强的棘刺女巫 (T3 Quilboar 5/6): Mission: cast 8 spells on this -> Blood Gems +2/+2 this game.
        (
            "BG37_037",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, target, .. } = e
                        && *side == me.side
                        && *target == me.eid
                        && c.counter_perm(me.side, me.eid, 1) == 8
                    {
                        let g = me.g();
                        gem_bonus(c, me.side, 2 * g, 2 * g);
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // BG37_042 地穴爬行者 (T3 Undead 5/6): Mission: 15 friendly minions die -> Undead +10 Atk this game.
        (
            "BG37_042",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Died { side, .. } = e
                        && *side == me.side
                        && c.counter_perm(me.side, me.eid, 1) == 15
                    {
                        let g = me.g();
                        c.bump_player_stat(me.side, |st| {
                            st.undead_atk = st.undead_atk.saturating_add(10 * g);
                        });
                    }
                }),
                listens: ev::DIED,
                ..E
            },
        ),
        // BG37_050 迸裂眼柄 (T3 Aberration 1/6): Whenever you summon an Aberration, give this and Deity +2/+1.
        (
            "BG37_050",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Summoned { side, eid, .. } = e
                        && *side == me.side
                        && *eid != me.eid
                        && c.minion(*eid).is_some_and(|m| m.is(Races::ABERRATION))
                    {
                        let g = me.g();
                        c.buff(me.eid, 2 * g, g);
                        buff_deity(c, me.side, 2 * g, g);
                    }
                }),
                listens: ev::SUMMONED,
                ..E
            },
        ),
        // BG37_180 机器人发射机 (T3 Mech 3/1): Divine Shield. Mission: 5 friendly shields lost -> 2 random Magnetic Mechs.
        (
            "BG37_180",
            Script {
                innate: Kw::DIVINE_SHIELD,
                on_event: Some(|c, me, e| {
                    if let Event::ShieldLost { side, .. } = e
                        && *side == me.side
                        && c.counter_perm(me.side, me.eid, 1) == 5
                    {
                        for _ in 0..(2 * me.g()) {
                            if let Some(id) = c.random_minion(|d| {
                                d.races.intersects(Races::MECH) && d.kw.has(Kw::MAGNETIC)
                            }) {
                                c.give_card(me.side, id);
                            }
                        }
                    }
                }),
                listens: ev::SHIELD_LOST,
                ..E
            },
        ),
        // BG37_232 无情的追猎者 (T3 Pirate 4/3): When sold, refresh Tavern and add 2 bounties costing 1.
        (
            "BG37_232",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Sold { side, eid, .. } = e
                        && *side == me.side
                        && *eid == me.eid
                    {
                        c.refresh_shop(me.side);
                        for _ in 0..(2 * me.g()) {
                            let b = BOUNTIES[c.g.rng.below(BOUNTIES.len())];
                            c.give_card(me.side, cid(b));
                        }
                    }
                }),
                listens: ev::SOLD,
                ..E
            },
        ),
        // BG37_512 无面通灵师 (T3 Aberration 5/1): Reborn. Activate(0): discard a card, give leftmost Aberration Reborn until next turn.
        (
            "BG37_512",
            Script {
                innate: Kw::REBORN,
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    if discard_one_hand(c, me.side) {
                        if let Some(t) = c
                            .friendly_where(me.side, |m| m.is(Races::ABERRATION))
                            .into_iter()
                            .next()
                        {
                            c.give_kw_temp(t, Kw::REBORN);
                        }
                    }
                })),
                ..E
            },
        ),
        // BG37_862 滑滑 (T3 Murloc 4/3): Activate(0): buff your Tavern spells this turn by +3/+3 (approx for hand spell buff).
        (
            "BG37_862",
            Script {
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    let g = me.g();
                    if let Some(p) = c.player(me.side) {
                        p.stats.spell_atk = p.stats.spell_atk.saturating_add(3 * g);
                        p.stats.spell_hp = p.stats.spell_hp.saturating_add(3 * g);
                    }
                })),
                ..E
            },
        ),
        // BG37_870 墓地潜伏者 (T3 Undead 5/5): Activate(0): destroy another friendly Undead to gain 2 Gold.
        (
            "BG37_870",
            Script {
                activate: Some((0, TargetSpec::FriendlyRace(Races::UNDEAD), |c, me, t| {
                    if t != me.eid && c.minion(t).is_some() {
                        c.destroy(t);
                        c.resolve_deaths();
                        c.gain_gold(me.side, 2 * me.g());
                    }
                })),
                ..E
            },
        ),
        // BG37_887 飘荡灯神 (T3 Elemental 6/5): Whenever a friendly minion gains a bonus keyword (approx: spell/shield/trigger -> +3/+4).
        (
            "BG37_887",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, .. } | Event::Magnetized { side, .. } = e
                        && *side == me.side
                    {
                        let g = me.g();
                        c.buff(me.eid, 3 * g, 4 * g);
                    }
                }),
                listens: ev::SPELL_CAST | ev::MAGNETIZED,
                ..E
            },
        ),
        // --- Tier 4 ---
        // BG37_007 痛苦汇集者 (T4 Demon 6/3): +1/+2 per damage hero took this game (approx: buff on HeroDamaged).
        (
            "BG37_007",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::HeroDamaged { side, amount, .. } = e
                        && *side == me.side
                        && *amount > 0
                    {
                        let g = me.g();
                        c.buff(me.eid, *amount * g, 2 * *amount * g);
                    }
                }),
                listens: ev::HERO_DAMAGED,
                ..E
            },
        ),
        // BG37_012 暮光截击飞龙 (T4 Dragon 3/5): EOT get a random Chromadrake (full 5-card pool).
        (
            "BG37_012",
            Script {
                end_of_turn: Some(|c, me| {
                    for _ in 0..me.g() {
                        let id = super::CHROMADRAKES[c.g.rng.below(super::CHROMADRAKES.len())];
                        c.give_card(me.side, cid(id));
                    }
                }),
                ..E
            },
        ),
        // BG37_018 原型构筑机 (T4 Mech 2/6): Once per combat, when you have space, summon an
        // Astral Automaton (golden when this is golden) copying bonus keywords.
        (
            "BG37_018",
            Script {
                start_of_combat: Some(|c, me| {
                    if let Some(m) = c.minion_mut(me.eid) {
                        m.counter = 0;
                    }
                    if !c.board_full(me.side) {
                        let (kw, gold) = c.minion(me.eid).map(|m| (m.kw, m.golden)).unwrap_or((Kw::NONE, false));
                        let bonus = Kw(kw.0 & (Kw::TAUNT.0 | Kw::DIVINE_SHIELD.0 | Kw::WINDFURY.0 | Kw::REBORN.0 | Kw::VENOMOUS.0 | Kw::STEALTH.0));
                        let aa_id = if gold {
                            cid("BG_TTN_401_G")
                        } else {
                            cid(ASTRAL_AUTOMATON)
                        };
                        let mut m = c.new_minion(me.side, aa_id);
                        m.kw = Kw(m.kw.0 | bonus.0);
                        if m.kw.has(Kw::DIVINE_SHIELD) {
                            m.shield_hits = m.shield_max.max(1);
                        }
                        if c.summon(me.side, me.pos + 1, m).is_some() {
                            if let Some(self_m) = c.minion_mut(me.eid) {
                                self_m.counter = 1;
                            }
                        }
                    }
                }),
                on_event: Some(|c, me, e| {
                    if !c.combat || !matches!(e, Event::Died { side, .. } if *side == me.side) {
                        return;
                    }
                    let Some((used, kw, gold)) = c.minion(me.eid).map(|m| (m.counter, m.kw, m.golden)) else {
                        return;
                    };
                    if used != 0 {
                        return;
                    }
                    if let Some(self_m) = c.minion_mut(me.eid) {
                        self_m.counter = 1;
                    }
                    let bonus = Kw(kw.0 & (Kw::TAUNT.0 | Kw::DIVINE_SHIELD.0 | Kw::WINDFURY.0 | Kw::REBORN.0 | Kw::VENOMOUS.0 | Kw::STEALTH.0));
                    let aa_id = if gold {
                        cid("BG_TTN_401_G")
                    } else {
                        cid(ASTRAL_AUTOMATON)
                    };
                    let mut m = c.new_minion(me.side, aa_id);
                    m.kw = Kw(m.kw.0 | bonus.0);
                    if m.kw.has(Kw::DIVINE_SHIELD) {
                        m.shield_hits = m.shield_max.max(1);
                    }
                    c.when_space(me.side, crate::engine::SpaceReq::Minion(m));
                }),
                listens: ev::DIED,
                ..E
            },
        ),
        // BG37_019 硬锤英雄 (T4 Mech 4/4): After friendly loses Divine Shield, give minions +1/+1 (improves on Magnetize).
        (
            "BG37_019",
            Script {
                on_event: Some(|c, me, e| match e {
                    Event::Magnetized { side, .. } if *side == me.side => {
                        c.counter_perm(me.side, me.eid, 1);
                    }
                    Event::ShieldLost { side, .. } if *side == me.side => {
                        let bonus = 1 + c.counter_perm(me.side, me.eid, 0);
                        let g = me.g();
                        for eid in c.friendly(me.side) {
                            c.buff(eid, bonus * g, bonus * g);
                        }
                    }
                    _ => {}
                }),
                listens: ev::SHIELD_LOST | ev::MAGNETIZED,
                ..E
            },
        ),
        // BG37_035 无畏的冒险者 (T4 Quilboar 5/5): Activate(1): play 2 Blood Gems on another friendly minion (+ distinct bonus kw).
        (
            "BG37_035",
            Script {
                activate: Some((1, TargetSpec::FriendlyOther, |c, me, t| {
                    let n = (2 + distinct_bonus_keywords(c, me.side)) * me.g();
                    for _ in 0..n {
                        c.play_gem(me.side, t);
                    }
                })),
                ..E
            },
        ),
        // BG37_038 残暴的刺棘野猪人 (T4 Quilboar 4/7): After spending 5 Gold, gain random bonus keyword until next turn.
        (
            "BG37_038",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::GoldSpent { side, amount } = e
                        && *side == me.side
                        && *amount > 0
                    {
                        let total = c.counter_perm(me.side, me.eid, *amount);
                        if total >= 5 {
                            c.counter_perm(me.side, me.eid, -total);
                            for _ in 0..me.g() {
                                give_random_bonus_kw_temp(c, me.eid);
                            }
                        }
                    }
                }),
                listens: ev::GOLD_SPENT,
                ..E
            },
        ),
        // BG37_039 萨隆邪铁巨怪 (T4 Undead 4/6): Whenever a friendly minion dies (overflow proxy), buff highest-HP minion +12/+12.
        (
            "BG37_039",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Died { side, .. } = e
                        && *side == me.side
                        && c.boards[me.side].len() >= c.g.cfg.board_size.saturating_sub(1)
                    {
                        if let Some(best) = c
                            .boards[me.side]
                            .iter()
                            .filter(|m| m.alive())
                            .max_by_key(|m| m.hp)
                            .map(|m| m.eid)
                        {
                            let g = me.g();
                            c.buff(best, 12 * g, 12 * g);
                        }
                    }
                }),
                listens: ev::DIED,
                ..E
            },
        ),
        // BG37_051 孢林感染者 (T4 Aberration 6/4): Deathrattle: summon two 1/1 Tentacles with this minion's Attack.
        (
            "BG37_051",
            Script {
                deathrattle: Some(|c, me| {
                    let atk = c.minion(me.eid).map(|m| m.atk).unwrap_or(0);
                    for _ in 0..(2 * me.g()) {
                        let m = c.new_minion(me.side, cid(TENTACLE));
                        if let Some(eid) = c.summon(me.side, me.pos, m) {
                            c.buff(eid, atk, 0);
                        }
                    }
                }),
                ..E
            },
        ),
        // BG37_110 化骨亡灵 (T4 Undead 4/4): Whenever you cast a spell on this, summon a 1/1 Skeleton (max 3/turn).
        (
            "BG37_110",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, target, .. } = e
                        && *side == me.side
                        && *target == me.eid
                    {
                        let n = c.counter_perm(me.side, me.eid, 1);
                        if n <= 3 * me.g() {
                            summon_n(c, me, SKELETON, 1, false);
                        }
                    }
                }),
                listens: ev::SPELL_CAST,
                ..E
            },
        ),
        // BG37_231 违规的银行职员 (T4 Pirate 5/6): Activate(1): reduce cost of all Tavern cards by 1.
        (
            "BG37_231",
            Script {
                activate: Some((1, TargetSpec::None, |c, me, _| {
                    let g = me.g();
                    if let Some(p) = c.player(me.side) {
                        for s in p.shop.iter_mut() {
                            let cur = s.price.unwrap_or(3);
                            if cur > 0 {
                                s.price = Some((cur - g).max(0));
                            }
                        }
                    }
                })),
                ..E
            },
        ),
        // BG37_304 越时坐骑 (T4 Dragon 4/6): Deathrattle & Rally: get Echoing Roar.
        (
            "BG37_304",
            Script {
                deathrattle: Some(|c, me| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(ECHOING_ROAR));
                    }
                }),
                rally: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(ECHOING_ROAR));
                    }
                }),
                ..E
            },
        ),
        // BG37_321 狡诈的变色龙 (T4 Beast 9/3): Activate(2): Discover a Deathrattle minion.
        (
            "BG37_321",
            Script {
                activate: Some((2, TargetSpec::None, |c, me, _| {
                    let tier = c.tier(me.side);
                    c.discover_minion(me.side, me.card, 3, |d| {
                        d.mech.has(Mech::DEATHRATTLE) && d.tier <= tier
                    });
                })),
                ..E
            },
        ),
        // BG37_327 巨硕恐狼 (T4 Beast 6/6): Rally: get Goldrinn's Blessing.
        (
            "BG37_327",
            Script {
                rally: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(GOLDRINN_BLESSING));
                    }
                }),
                ..E
            },
        ),
        // BG37_330 强大的尤尔查 (T4 Beast 4/4): Deathrattle: summon a 2/2 Ape (improved by Tavern spells cast this game).
        (
            "BG37_330",
            Script {
                deathrattle: Some(|c, me| {
                    let cast = c
                        .player_ref(me.side)
                        .map(|p| p.stats.tavern_spells_cast)
                        .unwrap_or(0);
                    let g = me.g();
                    let m = c.new_minion(me.side, cid(APE));
                    if let Some(eid) = c.summon(me.side, me.pos, m) {
                        c.buff(eid, cast * g, cast * g);
                    }
                }),
                ..E
            },
        ),
        // BG37_521 粘稠软泥怪 (T4 Aberration 4/6): Rally: get a Growing Ooze.
        (
            "BG37_521",
            Script {
                rally: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(GROWING_OOZE));
                    }
                }),
                ..E
            },
        ),
        // BG37_863 灰雾渗透者 (T4 Murloc 5/6): Mission: deal 15 damage -> get Brann's Blessing.
        (
            "BG37_863",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Damaged {
                        source, amount, ..
                    } = e
                        && *source == me.eid
                        && *amount > 0
                    {
                        let prev = c.counter_perm(me.side, me.eid, 0);
                        let now = c.counter_perm(me.side, me.eid, *amount);
                        if prev < 15 && now >= 15 {
                            c.give_card(me.side, cid(BRANN_BLESSING));
                        }
                    }
                }),
                listens: ev::DAMAGED,
                ..E
            },
        ),
        // BG37_864 豪壮的新兵 (T4 Murloc 6/6): Battlecry: give a minion in hand +6/+6 (improved by Tavern spells cast this turn proxy).
        (
            "BG37_864",
            Script {
                battlecry: Some(|c, me, _| {
                    let g = me.g();
                    let bonus = 6 * g;
                    let hand_minions: Vec<EntityId> = c
                        .player_ref(me.side)
                        .map(|p| {
                            p.hand
                                .iter()
                                .filter_map(|h| h.item.as_minion().map(|m| m.eid))
                                .collect()
                        })
                        .unwrap_or_default();
                    if !hand_minions.is_empty() {
                        let t = hand_minions[c.g.rng.below(hand_minions.len())];
                        c.buff(t, bonus, bonus);
                    }
                }),
                ..E
            },
        ),
        // BG37_886 整蛊灶火 (T4 Elemental 7/7): Mission: 8 spells/magnetizations -> get Surprise Elemental.
        (
            "BG37_886",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, .. } | Event::Magnetized { side, .. } = e
                        && *side == me.side
                        && c.counter_perm(me.side, me.eid, 1) == 8
                    {
                        c.give_card(me.side, cid(SURPRISE_ELEM));
                    }
                }),
                listens: ev::SPELL_CAST | ev::MAGNETIZED,
                ..E
            },
        ),
        // --- Tier 5-6 ---
        // BG37_022 鳄鱼人园丁 (T5 Murloc 4/6): After playing 3 minions, get a random Tier 3 Tavern spell.
        (
            "BG37_022",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Played { side, .. } = e
                        && *side == me.side
                    {
                        let n = c.counter_perm(me.side, me.eid, 1);
                        if n % 3 == 0 {
                            for _ in 0..me.g() {
                                if let Some(s) = c.random_spell(|d| d.tier == 3) {
                                    c.give_card(me.side, s);
                                }
                            }
                        }
                    }
                }),
                listens: ev::PLAYED,
                ..E
            },
        ),
        // BG37_023 血鳍智者 (T5 Murloc 6/8): EOT cast a copy of leftmost Tavern spell in hand (targeting self if possible).
        (
            "BG37_023",
            Script {
                end_of_turn: Some(|c, me| {
                    let spell = c.player_ref(me.side).and_then(|p| {
                        p.hand.iter().find_map(|h| {
                            let cid = h.item.card();
                            (db().get(cid).kind == crate::cards::CardKind::TavernSpell)
                                .then_some(cid)
                        })
                    });
                    if let Some(sp_id) = spell {
                        for _ in 0..me.g() {
                            c.cast_spell(me.side, sp_id, 0, me.eid, 0);
                        }
                    }
                }),
                ..E
            },
        ),
        // BG37_034 虚触大地祭司 (T5 Quilboar 6/7): On spell/magnetize (bonus kw proxy), play 2 Blood Gems on other friendly minions.
        (
            "BG37_034",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, .. } | Event::Magnetized { side, .. } = e
                        && *side == me.side
                    {
                        let n = 2 * me.g();
                        for eid in c.friendly_where(me.side, |m| m.eid != me.eid) {
                            for _ in 0..n {
                                c.play_gem(me.side, eid);
                            }
                        }
                    }
                }),
                listens: ev::SPELL_CAST | ev::MAGNETIZED,
                ..E
            },
        ),
        // BG37_049 污秽拷问者 (T5 Aberration 4/9): Whenever you summon an Aberration, give it +3 Atk (+ discarded cards).
        (
            "BG37_049",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Summoned { side, eid, .. } = e
                        && *side == me.side
                        && *eid != me.eid
                        && c.minion(*eid).is_some_and(|m| m.is(Races::ABERRATION))
                    {
                        let disc = c
                            .player_ref(me.side)
                            .map(|p| p.stats.cards_discarded)
                            .unwrap_or(0);
                        let atk = (3 + disc) * me.g();
                        c.buff(*eid, atk, 0);
                    }
                }),
                listens: ev::SUMMONED,
                ..E
            },
        ),
        // BG37_052 蹒跚的暗影魔 (T5 Aberration 4/8): Activate(0): discard up to 3 cards from hand, gain 1 Gold each.
        (
            "BG37_052",
            Script {
                activate: Some((0, TargetSpec::None, |c, me, _| {
                    let mut gained = 0;
                    for _ in 0..3 {
                        if discard_one_hand(c, me.side) {
                            gained += 1;
                        } else {
                            break;
                        }
                    }
                    if gained > 0 {
                        c.gain_gold(me.side, gained * me.g());
                    }
                })),
                ..E
            },
        ),
        // BG37_312 神殿守卫 (T5 Neutral 6/8): Activate(0): give another minion 2 random bonus keywords until next turn.
        (
            "BG37_312",
            Script {
                activate: Some((0, TargetSpec::FriendlyOther, |c, me, t| {
                    for _ in 0..(2 * me.g()) {
                        give_random_bonus_kw_temp(c, t);
                    }
                })),
                ..E
            },
        ),
        // BG37_324 罗缇，魔暴龙形态 (T5 Beast 10/10): Mission: deal 40 damage -> random Tier 7 minion.
        (
            "BG37_324",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::Damaged {
                        source, amount, ..
                    } = e
                        && *source == me.eid
                        && *amount > 0
                    {
                        let prev = c.counter_perm(me.side, me.eid, 0);
                        let now = c.counter_perm(me.side, me.eid, *amount);
                        if prev < 40 && now >= 40 {
                            if let Some(id) = c.random_minion(|d| d.tier == 7) {
                                c.give_card(me.side, id);
                            }
                        }
                    }
                }),
                listens: ev::DAMAGED,
                ..E
            },
        ),
        // BG37_514 噩兆软泥怪 (T5 Aberration 5/3): Battlecry & Deathrattle: get a Growing Ooze.
        (
            "BG37_514",
            Script {
                battlecry: Some(|c, me, _| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(GROWING_OOZE));
                    }
                }),
                deathrattle: Some(|c, me| {
                    for _ in 0..me.g() {
                        c.give_card(me.side, cid(GROWING_OOZE));
                    }
                }),
                ..E
            },
        ),
        // BG37_883 观潮元素 (T5 Elemental 4/9): EOT give Elementals +4/+3, repeated for each distinct bonus keyword.
        (
            "BG37_883",
            Script {
                end_of_turn: Some(|c, me| {
                    let reps = 1 + distinct_bonus_keywords(c, me.side);
                    let g = me.g();
                    let atk = 4 * reps * g;
                    let hp = 3 * reps * g;
                    for eid in c.friendly_where(me.side, |m| m.is(Races::ELEMENTAL)) {
                        c.buff(eid, atk, hp);
                    }
                }),
                ..E
            },
        ),
        // BG37_510 无情的看守 (T6 Aberration 5/11): Avenge(4): deal this minion's Attack to highest-HP enemy.
        (
            "BG37_510",
            Script {
                avenge: Some((4, 4, |c, me| {
                    let atk = c.minion(me.eid).map(|m| m.atk).unwrap_or(0);
                    if atk <= 0 {
                        return;
                    }
                    for _ in 0..me.g() {
                        if let Some(t) = c
                            .boards[1 - me.side]
                            .iter()
                            .filter(|m| m.alive())
                            .max_by_key(|m| m.hp)
                            .map(|m| m.eid)
                        {
                            c.damage(me.eid, t, atk);
                        }
                    }
                })),
                ..E
            },
        ),
        // BG37_888 沙漠决斗者 (T6 Elemental 6/6): On spell/magnetize (bonus kw proxy), give all friendly minions +6/+6.
        (
            "BG37_888",
            Script {
                on_event: Some(|c, me, e| {
                    if let Event::SpellCast { side, .. } | Event::Magnetized { side, .. } = e
                        && *side == me.side
                    {
                        let g = me.g();
                        for eid in c.friendly(me.side) {
                            c.buff(eid, 6 * g, 6 * g);
                        }
                    }
                }),
                listens: ev::SPELL_CAST | ev::MAGNETIZED,
                ..E
            },
        ),
    ]
}
