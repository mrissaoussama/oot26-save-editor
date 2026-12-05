"""Plain-English rules for each DamageCalculatorExtensionType, read by hand from the game code (version 1.0).

build_damage_ext.py copies these into damage_ext.json. Keys are the extension type names (or '#hash' when the
name is unknown), as they appear in damage_ext.json.

How to read them:
  "no damage"      = damage set to 0, but the hit still lands (it can still flinch or interrupt the enemy)
  "ignored"        = the whole hit is cancelled: no damage and no reaction
  "instant kill"   = damage set to the enemy's whole life
  body parts       = the alias sensor names in the actor's Phive ControllerSetParam (WeakPoint_01, Arm_R...)
  "weak-point hit" = damage attribute #2521722558. Arrows and slingshot seeds always carry it, and some rules
                     add it.
  "(partly decoded)" = parts were left out because the code depends on state that isn't named in the files.
Distances are in game units (metres).
"""

NOTES = {
    'Player': ['Does nothing (the class is empty).'],
    'TrickyDoor': ['Does nothing (the class is empty).'],
    '#2461023622': ['Does nothing (the class is empty). No actor uses it.'],
    'Npc': ['(partly decoded) Damage from hits is set to 0 while the NPC is in its normal state, so NPCs can be '
            'knocked about but not hurt. Strong flinches are turned into light ones.'],
    'Quadruped': ['(partly decoded) Hits are ignored when they come from the actor riding it. No actor uses it.'],
    'Horse': ['(partly decoded) Hits from Link while he is riding the horse are ignored.'],
    'Dekubaba': ['Does not change damage. It only records Deku Nut and other stun hits for its own AI.'],
    'Moblin': [
        'Arrows and slingshot seeds work normally.',
        'A bomb (primary type Bomb) that goes off in front of it does no damage.',
        'Any other hit coming from inside its front cone (MoblinParam.GuardAngle, 100 degrees) does no damage '
        'and causes no flinch: the spear/shield blocks it. A hookshot from the front is ignored. Hits from the '
        'sides and back work normally.'],
    'MoblinClub': [
        'Arrows and slingshot seeds work normally.',
        'Any other hit from inside its front cone (MoblinClubParam.GuardAngle, 100 degrees) does no damage and '
        'no flinch. A hookshot from the front is ignored. Hits from the sides and back work normally.'],
    'Amos': [
        'Before it wakes up, every hit is ignored.',
        'Boomerang and hookshot: no damage (stun only).',
        'Only bombs, the hammer and Deku Nuts count. Every other hit is ignored.'],
    'Beamos': [
        'Only beams, the hammer, bombs and Deku Nuts do damage. Everything else does no damage.',
        'A hit with no damage still flinches it when it lands on the eye (head) facing the attacker '
        '(within about 80 degrees of where the eye aims). Fire damage makes it flinch lightly.'],
    'DungeonBossDodongo': [
        'While DungeonBossDodongo_IsValidWeakPoint is set (mouth open) and the hit lands on WeakPoint_01 '
        '(tongue):',
        '- a bomb does DodongoCommonParam.BombDamage instead of its normal damage',
        '- a slingshot seed is ignored',
        'Hits on the rest of its body follow the normal damage rates.'],
    'Dodongo': [
        'Deku Nut, boomerang and hookshot: no damage (stun only).',
        'A bomb that hits it during one of its actions sets Dodongo_IsHitBomb (it eats the bomb). '
        'Damage is not changed.'],
    'BabyDodongo': ['Only fire, arrows and bombs count, plus a few contact hits. Every other hit is ignored.'],
    'DungeonBossGanondorf': [
        'His own energy ball ("ガノンドロフの光弾") does no damage when it hits him. Reflecting it stuns him '
        'through other code instead.',
        'While Ganondorf_Common_CurrentDarknessAuraType is 0: only the hookshot can hurt him, during one action; '
        'other hits do nothing.',
        'While it is 1: only a light arrow hit during his chance-time action counts (it sets '
        'Gaonondorf_Common_IsDamageTriggerForChanceTime). Every other hit is ignored.',
        'Any other aura type: every hit is ignored.'],
    'BigOcto': [
        'Arrows, fire and slingshot seeds are ignored.',
        'A bomb that goes off within 3.0 of the "WeakPoint_Ball" bone while Enemy_MiddleBoss_IsWeakPointOpen '
        'is set becomes a 2-damage sword hit. Bombs further away follow the normal damage rates.',
        'Hits on WeakPoint_01 count as weak-point hits, except the boomerang.'],
    'Peahat': [
        '(partly decoded) Fire kills it instantly.',
        'Its own blades and the larva attacks do no damage to it.',
        'Hits on the spinning blade (WeakPoint_01) do nothing.',
        'Deku Nut, hookshot and the Suns/Storms songs do no damage. A Deku Nut can still stun it when it is '
        'asleep at night.',
        'At night a bomb only counts when it goes off within 1.5 of its "Tail_1" bone, and not while it is '
        'sitting on the ground.'],
    'Volvagia': [
        'Fire arrows and shockwaves are ignored.',
        'Before its mask is cracked (DungeonBossVolvagia_IsCrackedMask off): the hammer always does exactly 3 '
        'damage, an ice arrow does 0 (freeze only), and every other hit is ignored.',
        'After the mask is cracked: a bomb only counts within 1.8 of the head. Any other hit must be a '
        'weak-point hit (arrows, seeds or a hit on the weak point) or it is ignored.'],
    'Ganon': [
        '(partly decoded) First phase: only hits on WeakPoint_01 (tail) do damage. Every other hit does no '
        'damage and no flinch, except a light arrow on the head at the right moment.',
        'Second phase (SecondHalfBattle): his third eye has its own life '
        '(DungeonBossGanon_ThirdEyeWeakPointLife), and while DungeonBossGanon_IsEnableWeaknessInvincible is set '
        'his real life does not go down. When that life reaches 0 the eye breaks and chance time starts. The '
        'hand weak points (Arm_R/Arm_L) have their own life counters too.',
        'After the third eye breaks, sword or light hits on the head (WeakPoint_02) do 1/9 of his max life each '
        '(the final-rush hits).'],
    'IronKnuckle': [
        'While it has armour (HasArmor): only swords, the hammer and bombs do damage. Everything else does none.',
        'Without armour: the hookshot is ignored.',
        'During its stand-up action one hit can take at most IronKnuckleParam.MaxDamageDuringStandUpAction.'],
    'Keese': [
        "Fire Keese are not hurt by Din's Fire (the hit is ignored).",
        '(partly decoded) One kind of contact hit is also ignored.'],
    'ScrubDeku': [
        'While it is hidden in its flower (ScrubDeku_IsDive), only the hammer can hit it. Everything else is '
        'ignored.',
        'Its own reflected nut ("デクの実（デクナッツの攻撃専用）") and the hammer shockwave do no damage during '
        'one of its actions. They still stun it.'],
    'ScrubMad': [
        'While it is hidden in its flower (ScrubDeku_IsDive), only the hammer can hit it.',
        'Its own reflected nut and the hammer shockwave do no damage during some of its actions, and in some '
        'states they are ignored completely.'],
    'ScrubBusiness': [
        'While it is hidden in its flower (ScrubDeku_IsDive), only the hammer can hit it.',
        'In one of its states (after it surrenders) damage is set to 0.'],
    'BrokenBox': [
        'Walking or bumping into it does nothing; rolling into it works.',
        'A plain arrow is ignored. Fire, ice and light arrows break it instantly.'],
    'Bubble': [
        '(partly decoded) While it is wearing fire (BubbleBase_IsFireWearingMode), hits are ignored.',
        'In its fire state only fire arrows that land close (within 3.0) count.'],
    'TorchSlug': [
        'The hammer kills it instantly.',
        'Fire does no damage and causes no flinch, unless it is guarding with its flame '
        '(Enemy_TorchSlug_IsFireGuard).'],
    'Tailpasaran': [
        'Hits that land only on its head (the body part named Leg_R in its files) do no damage, except fire '
        'and bombs that also hit its tail.'],
    '#1980327387': [
        '(partly decoded) Barinade. Hitting only its tentacles (the body part named Leg_R) does no damage and '
        'no flinch; it marks them as hit instead.',
        'CurrentFormType 1 (shielded by jellyfish): no damage from anything.',
        'CurrentFormType 0: only a boomerang weak-point hit does damage, and only on WeakPoint_01 to 03.',
        'Forms 2 and 3: only hits on Arm_L or WeakPoint_01 to 03 do damage. The boomerang stuns instead of '
        'hurting.'],
    'DungeonBossGohma': [
        'While DungeonBossGohma_IsEnabledGuard is set (eye closed / guarding), every hit is ignored.',
        'Otherwise arrows and seeds work anywhere. Every other hit must land on WeakPoint_01 (the eye) or it '
        'is ignored.'],
    'ReDead': [
        '(partly decoded) Unless it is in one state: slingshot seeds and the boomerang do no damage, and '
        'neither do arrows or fire, ice and light hits. Swords and other weapons work normally.'],
    'DeadHand': ['A plain arrow is ignored. Fire, ice and light arrows work.'],
    'DeadHandHand': ['A plain arrow is ignored. Fire, ice and light arrows work.'],
    '#3824658393': [
        'Bomb flower. While it is waiting or regrowing, it only reacts to a bomb blast (it explodes too), '
        'fire, the hookshot, the hammer and fire, ice or light arrows. Every other hit is ignored.'],
    'HammerPillar': ['Hits from behind (more than 90 degrees off its front) are ignored. No actor uses it.'],
    'WallCrack': [
        'A thrown silver rock ("汎用もてる岩_B_01(銀のグローブ)") always does 100 damage (it breaks).',
        'A bomb marks the wall for breaking. Other hits follow the normal damage rates.'],
    '#3297727569': [
        'Peahat larva. Its own attack does no damage to it.',
        'The Suns and Storms songs are ignored.'],
    'SkullKid': ['Only swords count. Every other hit is ignored. No actor uses it.'],
    'Freezard': [
        'Fire, and light arrows, kill it instantly (99 damage).',
        'A plain arrow and an ice arrow do no damage.',
        'With large (two-handed) weapons a 1-damage hit does nothing. A 2-damage hit also does nothing when it '
        'is a fully charged spin attack or a jump attack.',
        'Hits from the actor it is tied to do no damage.'],
    'DarkLink': [
        'Shockwaves are ignored.',
        'Does not change other damage. It changes how hard he flinches: frozen hits cause no flinch while '
        'Enemy_MiddleBoss_DarkLink_IsEnabledArmor is set, and a hit that drops his life past a threshold '
        'causes a big flinch.'],
    'JabuTentacle': [
        'Only hits on WeakPoint_01 count. Hits anywhere else do no damage and no flinch.',
        'On the weak point only the boomerang works, or any hit during its LargeAttack action. Others are '
        'ignored.'],
    'IcePillar': [
        'Ice arrows are ignored and plain arrows do no damage. Fire and light arrows work. Non-arrow hits '
        'follow the normal damage rates.'],
    'Grass': ['A plain arrow does no damage. No actor uses it.'],
    '#3784514103': ['A plain arrow does no damage (fire, ice and light arrows work). No actor uses it.'],
    'Morpha': ['During its Ride action (holding Link) only the hookshot can hit it. Every other hit is ignored.'],
    'PoeBase': ['Fire or light hits that do any damage kill it instantly.'],
    'SkulltulaGold': ['While it is in one state, arrows, bombs, fire, slingshot seeds, the boomerang and the '
                      'hookshot are ignored.'],
    'Wolfos': ['Hits from behind, outside WolfosParam.WeakPointDamageAngle (120 degrees), do 100x damage. '
               'No actor uses it: the real Wolfos uses EnemyBase, which changes nothing.'],
    '#56828419': ['Only bombs count, and only when the blast has a clear line to its "Tgt" sensor. Every other '
                  'hit is ignored. No actor uses it.'],
    '#1839612358': ['Every hit is ignored. A bomb during its idle animations sets IsDamageBomb instead. '
                    'No actor uses it.'],
    'BongoBongo': [
        'Damage is set to 0 unless one of these is true:',
        '- explosion (bomb): the blast point is within BongoBongoParam.BombLength (2.5) of the "Eyeball" bone, '
        'measured in 3D, so height counts',
        '- fully charged spin attack: within BongoBongoParam.ChargeAttackLength (5.0) of the eyeball, measured '
        'flat (height ignored)',
        '- any other hit: only when it lands on WeakPoint_01 (the eye)',
        'During its PreparatoryOperation01 and RushAttack actions the hookshot does 2 damage.',
        'A cancelled hit can still interrupt it (for example a bomb stopping its dash) while doing no damage.'],
    'BongoBongoHand': [
        'Every hit is ignored while Enemy_DungeonBoss_BongoBongo_IsRideSupperArmor is set, or while the parent '
        'BongoBongo has Enemy_DungeonBoss_BongoBongo_IsSyncSuperArmor set.'],
}
