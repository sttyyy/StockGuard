from confluent_kafka.admin import AdminClient,NewTopic
import time
a=AdminClient({'bootstrap.servers':'127.0.0.1:19092'})
for i in range(12):
 try:
  names=a.list_topics(timeout=3).topics
  break
 except Exception:
  if i==11:raise
  time.sleep(1)
topics=['stock.'+x for x in 'raw cleaned features risk.alert quality.issue deadletter'.split()]
new=[NewTopic(n,1,1) for n in topics if n not in names]
if new:
 for result in a.create_topics(new).values():result.result(timeout=15)
print('Kafka ready')
