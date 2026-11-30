#include "inspectable-drop-tail-queue.h"

namespace ns3
{

NS_OBJECT_ENSURE_REGISTERED(InspectableDropTailQueue);

TypeId
InspectableDropTailQueue::GetTypeId()
{
    static TypeId tid = TypeId("ns3::InspectableDropTailQueue<Packet>")
                            .SetParent<Queue<Packet>>()
                            .SetGroupName("SatelliteNetwork")
                            .AddConstructor<InspectableDropTailQueue>()
                            .AddAttribute("MaxSize",
                                          "The max queue size",
                                          QueueSizeValue(QueueSize("100p")),
                                          MakeQueueSizeAccessor(&QueueBase::SetMaxSize, &QueueBase::GetMaxSize),
                                          MakeQueueSizeChecker());
    return tid;
}

bool
InspectableDropTailQueue::Enqueue(Ptr<Packet> item)
{
    return DoEnqueue(GetContainer().end(), item);
}

Ptr<Packet>
InspectableDropTailQueue::Dequeue()
{
    return DoDequeue(GetContainer().begin());
}

Ptr<Packet>
InspectableDropTailQueue::Remove()
{
    return DoRemove(GetContainer().begin());
}

Ptr<const Packet>
InspectableDropTailQueue::Peek() const
{
    return DoPeek(GetContainer().begin());
}

} // namespace ns3
