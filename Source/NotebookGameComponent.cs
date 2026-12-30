using System.Collections.Generic;
using System.Linq;
using HarmonyLib;
using RimWorld;
using UnityEngine;
using Verse;

namespace RimLLM
{
    // Keep the old class and save key readable for inventories in pre-role saves.
    public sealed class Notebook : ThingWithComps { }

    public sealed class NotebookGameComponent : GameComponent
    {
        private Pawn teller;
        private Thing legacyNotebook;
        private Dictionary<int, int> combatTicks = new Dictionary<int, int>();
        private bool initialized;
        public Pawn Teller => teller;

        public NotebookGameComponent(Game game) { }

        public override void ExposeData()
        {
            Scribe_References.Look(ref teller, "RimLLMDiaryTeller");
            Scribe_References.Look(ref legacyNotebook, "RimLLMNotebook");
            Scribe_Collections.Look(ref combatTicks, "RimLLMCombatTicks", LookMode.Value, LookMode.Value);
            if (Scribe.mode == LoadSaveMode.PostLoadInit && combatTicks == null)
                combatTicks = new Dictionary<int, int>();
        }

        public static bool Eligible(Pawn pawn) =>
            pawn != null && !pawn.Destroyed && !pawn.Dead && pawn.IsFreeColonist && !pawn.IsQuestLodger();

        public void Initialize()
        {
            if (initialized) return;
            initialized = true;
            if (legacyNotebook != null && !legacyNotebook.Destroyed)
            {
                Pawn owner = (legacyNotebook.ParentHolder as Pawn_InventoryTracker)?.pawn;
                if (teller == null && Eligible(owner) &&
                    PawnsFinder.AllMapsCaravansAndTravellingTransporters_Alive_FreeColonists_NoLodgers.Contains(owner))
                    teller = owner;
                legacyNotebook.Destroy();
            }
            legacyNotebook = null;
            if (!Eligible(teller)) Choose(null);
        }

        public override void GameComponentTick()
        {
            Initialize();
            if (Find.TickManager.TicksGame % 60 != 0) return;
            if (!Eligible(teller)) Choose(teller == null ? null : $"{teller.LabelShort} is no longer available.");
        }

        public void NoteCombat(Pawn a, Pawn b)
        {
            if (a == null || b == null || !a.HostileTo(b)) return;
            int now = Find.TickManager.TicksGame;
            if (Eligible(a)) combatTicks[a.thingIDNumber] = now;
            if (Eligible(b)) combatTicks[b.thingIDNumber] = now;
        }

        public void Lost(Pawn pawn, string reason)
        {
            if (pawn == teller) Choose($"{pawn.LabelShort} {reason}.");
        }

        private void Choose(string reason)
        {
            int now = Find.TickManager.TicksGame;
            // Prefer participants in recent combat, then other local survivors.
            Pawn successor = PawnsFinder.AllMapsCaravansAndTravellingTransporters_Alive_FreeColonists_NoLodgers
                .Where(p => p != teller && Eligible(p))
                .OrderByDescending(p => combatTicks.TryGetValue(p.thingIDNumber, out int tick) &&
                                        now - tick <= 6 * 2500 ? tick : -1)
                .ThenByDescending(p => teller != null && p.MapHeld != null && p.MapHeld == teller.MapHeld)
                .ThenBy(p => p.thingIDNumber).FirstOrDefault();
            Assign(successor, reason);
        }

        public void Assign(Pawn next, string reason = null)
        {
            if (teller == next) return;
            teller = next;
            ChronicleGameComponent.Safely(r => r.RecordTeller(next));
            string prefix = reason == null ? "" : reason + " ";
            if (next != null)
                Messages.Message(prefix + $"{next.LabelShort} assumes the diary teller role.", next, MessageTypeDefOf.NeutralEvent);
            else
                Messages.Message(prefix + "No one remains to assume the diary teller role.", MessageTypeDefOf.NeutralEvent);
        }
    }

    [HarmonyPatch(typeof(KidnappedPawnsTracker), nameof(KidnappedPawnsTracker.Kidnap))]
    internal static class DiaryTellerKidnapped
    {
        private static void Postfix(KidnappedPawnsTracker __instance, Pawn pawn)
        {
            if (__instance.KidnappedPawnsListForReading.Contains(pawn))
                ChronicleGameComponent.Safely(r => Current.Game.GetComponent<NotebookGameComponent>().Lost(pawn, "was kidnapped"));
        }
    }

    [HarmonyPatch(typeof(SocialCardUtility), nameof(SocialCardUtility.DrawSocialCard))]
    internal static class DiaryTellerRow
    {
        private static void Prefix(ref Rect rect, Pawn pawn)
        {
            if (Current.ProgramState != ProgramState.Playing || !NotebookGameComponent.Eligible(pawn)) return;
            var role = Current.Game.GetComponent<NotebookGameComponent>();
            // Leave the tab's upper-right corner free for the close button used by UI mods.
            const float rightInset = 36f;
            Rect row = new Rect(rect.x + 10f, rect.y + 6f, rect.width - 10f - rightInset, 30f);
            rect.yMin += 36f;
            if (role.Teller == pawn)
            {
                Widgets.Label(row, "This colonist is the diary teller.");
                return;
            }
            Rect button = new Rect(row.xMax - 164f, row.y, 164f, row.height);
            row.xMax = button.xMin - 6f;
            Widgets.Label(row, "Diary teller: " + (role.Teller?.LabelShort ?? "None"));
            if (Widgets.ButtonText(button, "Make diary teller")) role.Assign(pawn);
        }
    }
}
