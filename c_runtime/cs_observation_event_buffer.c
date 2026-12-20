#include "cs_observation_event_buffer.h"

#include <string.h>

bool cs_observation_event_buffer_init(CsObservationEventBuffer *buffer,
	                                    CsExecutionEvent *events,
	                                    uint32_t capacity,
	                                    CsObservationBufferOverflowPolicy overflow_policy)
{
	if (buffer == NULL || events == NULL || capacity == 0u ||
	    overflow_policy > CS_OBSERVATION_BUFFER_FAULT)
		return false;
	*buffer = (CsObservationEventBuffer){
		.events = events,
		.capacity = capacity,
		.overflow_policy = overflow_policy,
	};
	return true;
}

CsObservationBufferPushResult cs_observation_event_buffer_push(CsObservationEventBuffer *buffer,
	                                                             const CsExecutionEvent *event)
{
	if (buffer == NULL || event == NULL || buffer->events == NULL || buffer->capacity == 0u)
		return CS_OBSERVATION_BUFFER_FAULTED;
	if (buffer->stopped) {
		buffer->dropped++;
		return CS_OBSERVATION_BUFFER_STOPPED;
	}
	if (buffer->count == buffer->capacity) {
		buffer->dropped++;
		if (buffer->overflow_policy == CS_OBSERVATION_BUFFER_STOP) {
			buffer->stopped = true;
			return CS_OBSERVATION_BUFFER_STOPPED;
		}
		if (buffer->overflow_policy == CS_OBSERVATION_BUFFER_FAULT)
			return CS_OBSERVATION_BUFFER_FAULTED;
		return CS_OBSERVATION_BUFFER_DROPPED;
	}
	const uint32_t tail = (buffer->head + buffer->count) % buffer->capacity;
	memcpy(&buffer->events[tail], event, sizeof(*event));
	buffer->count++;
	buffer->accepted++;
	return CS_OBSERVATION_BUFFER_ACCEPTED;
}

bool cs_observation_event_buffer_pop(CsObservationEventBuffer *buffer, CsExecutionEvent *event)
{
	if (buffer == NULL || event == NULL || buffer->events == NULL || buffer->count == 0u)
		return false;
	memcpy(event, &buffer->events[buffer->head], sizeof(*event));
	buffer->head = (buffer->head + 1u) % buffer->capacity;
	buffer->count--;
	return true;
}

void cs_observation_event_buffer_listener(const CsExecutionEvent *event, void *context)
{
	CsObservationEventBuffer *buffer = context;
	(void)cs_observation_event_buffer_push(buffer, event);
}
