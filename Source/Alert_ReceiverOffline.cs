using RimWorld;

namespace RimLLM
{
    public sealed class Alert_ReceiverOffline : Alert
    {
        public Alert_ReceiverOffline()
        {
            defaultLabel = "RimLLM server offline";
            defaultExplanation = "The local event receiver is unavailable. RimLLM queues events on disk and sends them when the receiver reconnects. Start dev/main.py to resume delivery.";
            defaultPriority = AlertPriority.Medium;
        }

        public override AlertReport GetReport() => EventDelivery.ReceiverOffline;
    }
}
