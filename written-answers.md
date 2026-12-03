# Answers to the 3 questions.

### 1.

Honestly, I'm not familiar with the knowledge of this aspect. I guess this situation occurs because the newer version actually try to replace the "user.display_name" with "user.full_name", and when the older version try to request with "user.display_name", the server does not have a proper mechanism to reflect the request to the newer "user.full_name" and can not reach to the right data.

### 2.

Change of cache TTL does not make a huge difference to the situation. If the rate of request or response that need to leverage the cache becomes higher, simply quicken the TTL will be useless. What really matters is the way to dynamically update and manage the cache itself. My opinion is, develop a timely system to handle the cache-related responses, which can check whether a certification exist in the cache and make proper responses. For example, if a certification is no longer exist in the cache, the system should reload it from storage and renew the status of cache, instead of try to read a data that already not exist. And any command about a certification should check whether it is changed or deleted.

### 3.

The suddenly rise of latency of service B triggers the retry mechanism of service A, which makes the service A continually resend the retry request from the /report endpoint. But due to the latency, service send millions request that do not get a response, which greatly costs the computing resources and finally lead to a huge impact on other endpoints. The /report endpoint should count the return time and when there a requests that do not being timely responses simultaneously, the endpoint should stop service or report a issue, instead of keep trying and waste a lot of computing resources.	