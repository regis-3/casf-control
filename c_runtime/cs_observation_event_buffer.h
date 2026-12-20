#ifndef CS_OBSERVATION_EVENT_BUFFER_H
#define CS_OBSERVATION_EVENT_BUFFER_H

#include "cs_execution.h"

typedef enum {
	CS_OBSERVATION_BUFFER_DROP_NEWEST = 0,
	CS_OBSERVATION_BUFFER_STOP = 1,
	CS_OBSERVATION_BUFFER_FAULT = 2,
} CsObservationBufferOverflowPolicy;

typedef enum {
	CS_OBSERVATION_BUFFER_ACCEPTED = 0,
	CS_OBSERVATION_BUFFER_DROPPED = 1,
	CS_OBSERVATION_BUFFER_STOPPED = 2,
	CS_OBSERVATION_BUFFER_FAULTED = 3,
} CsObservationBufferPushResult;

typedef struct {
	CsExecutionEvent *events;
	uint32_t capacity;
	uint32_t head;
	uint32_t count;
	uint32_t accepted;
	uint32_t dropped;
	CsObservationBufferOverflowPolicy overflow_policy;
	bool stopped;
} CsObservationEventBuffer;

bool cs_observation_event_buffer_init(CsObservationEventBuffer *buffer,
	                                    CsExecutionEvent *events,
	                                    uint32_t capacity,
	                                    CsObservationBufferOverflowPolicy overflow_policy);
CsObservationBufferPushResult cs_observation_event_buffer_push(CsObservationEventBuffer *buffer,
	                                                             const CsExecutionEvent *event);
bool cs_observation_event_buffer_pop(CsObservationEventBuffer *buffer, CsExecutionEvent *event);
void cs_observation_event_buffer_listener(const CsExecutionEvent *event, void *context);

#endif
