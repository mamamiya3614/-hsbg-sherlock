//! Patch 37.2.2 new Tavern spells (Season 15: Warped Empire).

use super::*;

const ANY: TargetSpec = TargetSpec::FriendlyOrTavern;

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

fn invocation(c: &mut Ctx, me: Me, t: EntityId, atk: i32, hp: i32, kw: Kw) {
    spell_buff(c, me, t, atk, hp);
    if c.find_any(t).is_some_and(|m| m.is(Races::ELEMENTAL)) {
        c.give_kw_temp(t, kw);
    }
}

pub fn scripts() -> Vec<(&'static str, Script)> {
    vec![
        // Invocation of Earth (T2, 1g): +3/+3; if Elemental, Taunt until next turn.
        (
            "BG37_891",
            Script {
                shown: Some(|c, sh| shown_spell_stats(c, sh, 3, 3)),
                ..tsp(ANY, |c, me, t| invocation(c, me, t, 3, 3, Kw::TAUNT))
            },
        ),
        // Invocation of Fire (T3, 1g): +4/+4; if Elemental, Reborn until next turn.
        (
            "BG37_892",
            Script {
                shown: Some(|c, sh| shown_spell_stats(c, sh, 4, 4)),
                ..tsp(ANY, |c, me, t| invocation(c, me, t, 4, 4, Kw::REBORN))
            },
        ),
        // Invocation of Air (T4, 1g): +5/+5; if Elemental, Windfury until next turn.
        (
            "BG37_893",
            Script {
                shown: Some(|c, sh| shown_spell_stats(c, sh, 5, 5)),
                ..tsp(ANY, |c, me, t| invocation(c, me, t, 5, 5, Kw::WINDFURY))
            },
        ),
        // Invocation of Water (T5, 1g): +6/+6; if Elemental, Divine Shield until next turn.
        (
            "BG37_890",
            Script {
                shown: Some(|c, sh| shown_spell_stats(c, sh, 6, 6)),
                ..tsp(ANY, |c, me, t| invocation(c, me, t, 6, 6, Kw::DIVINE_SHIELD))
            },
        ),
        // Command the Elements (T5, 3g): get all 4 Elemental Invocations.
        (
            "BG37_894",
            sp(|c, me, _| {
                for id in ["BG37_891", "BG37_892", "BG37_893", "BG37_890"] {
                    c.give_card(me.side, cid(id));
                }
            }),
        ),
        // Goldrinn's Blessing (T4, 1g): Beasts have +2/+2 this game (wherever they are).
        (
            "BG37_320",
            Script {
                shown: Some(|c, sh| shown_spell_stats(c, sh, 2, 2)),
                ..sp(|c, me, _| {
                    let (ea, eh) = c.spell_extra(me.side);
                    let atk = 2i32.saturating_add(ea);
                    let hp = 2i32.saturating_add(eh);
                    c.bump_player_stat(me.side, |st| {
                        st.beast_atk = st.beast_atk.saturating_add(atk);
                        st.beast_hp = st.beast_hp.saturating_add(hp);
                    });
                })
            },
        ),
        // Unholy Ritual (T3, 1g): give an Undead "Deathrattle: Summon a 1/1 Skeleton."
        (
            "BG37_900",
            Script {
                spell: Some(|c, me, t| {
                    if let Some(m) = c.find_any_mut(t) {
                        m.attached.push(me.card);
                    }
                }),
                spell_target: TargetSpec::AnyRace(Races::UNDEAD),
                deathrattle: Some(|c, me| summon_n(c, me, SKELETON, me.g() as usize, false)),
                ..E
            },
        ),
        // Tumultuous Growth (T4, 2g): choose a minion; cast 2 random Tavern spells targeting it if possible.
        (
            "BG37_901",
            tsp(ANY, |c, me, t| {
                let tier = c.tier(me.side);
                let self_id = me.card;
                for _ in 0..2 {
                    if let Some(sp_id) = c.random_spell(|d| d.tier <= tier && d.cid != self_id) {
                        let pick_t = if c.find_any(t).is_some() { t } else { 0 };
                        c.cast_spell(me.side, sp_id, 0, pick_t, 0);
                    }
                }
            }),
        ),
        // Dragonstorm (T6, 3g): give your Dragons "At the end of your turn, gain +2/+2."
        (
            "BG37_311",
            Script {
                shown: Some(|c, sh| shown_spell_stats(c, sh, 2, 2)),
                spell: Some(|c, me, _| {
                    let dragons = c.friendly_where(me.side, |m| m.is(Races::DRAGON));
                    for e in dragons {
                        if let Some(m) = c.minion_mut(e) {
                            m.attached.push(me.card);
                        }
                    }
                }),
                end_of_turn: Some(|c, me| {
                    let g = me.g();
                    c.buff(me.eid, 2 * g, 2 * g);
                }),
                ..E
            },
        ),
    ]
}
