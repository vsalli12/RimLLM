using System;
using System.Collections.Generic;
using HarmonyLib;
using RimWorld;
using Verse;
using static RimLLM.ChronicleData;

namespace RimLLM
{
    [HarmonyPatch(typeof(Quest), nameof(Quest.Accept), new[] { typeof(Pawn) })]
    internal static class RecordQuestAccepted
    {
        private static void Prefix(Quest __instance, out bool __state)
        {
            __state = !__instance.hidden && !__instance.hiddenInUI && __instance.acceptanceTick < 0;
        }

        private static void Postfix(Quest __instance, bool __state)
        {
            if (!__state || __instance.acceptanceTick < 0) return;
            ChronicleGameComponent.Safely(r => r.Emit("quest.accepted",
                Object("quest_id", __instance.id, "label", __instance.name)));
        }
    }

    [HarmonyPatch(typeof(TradeDeal), nameof(TradeDeal.TryExecute))]
    internal static class RecordTrade
    {
        // TryExecute resets the deal before it returns. Snapshot the goods first,
        // excluding settlement currency because the game can still cap payment.
        private static void Prefix(TradeDeal __instance, out List<object> __state)
        {
            __state = null;
            if (TradeSession.giftMode) return;
            var items = new List<object>();
            ChronicleGameComponent.Safely(r =>
            {
                var currency = __instance.CurrencyTradeable;
                foreach (Tradeable line in __instance.AllTradeables)
                {
                    if (line == currency || line.ActionToDo == TradeAction.None) continue;
                    bool bought = line.ActionToDo == TradeAction.PlayerBuys;
                    var pawn = line.AnyThing as Pawn;
                    items.Add(Object("action", bought ? "bought" : "sold",
                        "count", Math.Abs(line.CountToTransfer), "label", pawn?.LabelShort ?? line.Label,
                        "pawn_id", pawn?.GetUniqueLoadID(),
                        "slave", pawn != null && pawn.RaceProps.Humanlike &&
                            (bought ? pawn.guest?.joinStatus == JoinStatus.JoinAsSlave : pawn.IsSlave)));
                }
            });
            __state = items;
        }

        private static void Postfix(bool __result, bool actuallyTraded, List<object> __state)
        {
            if (!__result || !actuallyTraded || __state == null || __state.Count == 0) return;
            ChronicleGameComponent.Safely(r => r.Emit("trade.completed", Object(
                "trader_kind", TradeSession.trader?.TraderKind?.label,
                "faction", TradeSession.trader?.Faction?.Name, "items", __state)));
        }
    }
}
