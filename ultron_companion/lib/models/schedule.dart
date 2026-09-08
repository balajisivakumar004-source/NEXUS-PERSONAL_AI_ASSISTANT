class Schedule {
  final String scheduleId;
  final String userId;
  final String createdByDevice;
  final String title;
  final String date;
  final String time;
  final String timezone;
  final String recurrence;
  final String status;
  final String createdAt;
  final String updatedAt;
  final String nextTriggerAt;

  Schedule({
    required this.scheduleId,
    required this.userId,
    required this.createdByDevice,
    required this.title,
    required this.date,
    required this.time,
    required this.timezone,
    required this.recurrence,
    required this.status,
    required this.createdAt,
    required this.updatedAt,
    required this.nextTriggerAt,
  });

  factory Schedule.fromJson(Map<String, dynamic> json) {
    return Schedule(
      scheduleId: json['schedule_id'] ?? json['id'] ?? '',
      userId: json['user_id'] ?? 'authenticated_user',
      createdByDevice: json['created_by_device'] ?? 'pc',
      title: json['title'] ?? json['message'] ?? '',
      date: json['date'] ?? '',
      time: json['time'] ?? '',
      timezone: json['timezone'] ?? 'Asia/Kolkata',
      recurrence: json['recurrence'] ?? 'none',
      status: json['status'] ?? 'pending',
      createdAt: json['created_at'] ?? '',
      updatedAt: json['updated_at'] ?? '',
      nextTriggerAt: json['next_trigger_at'] ?? '',
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'schedule_id': scheduleId,
      'id': scheduleId,
      'user_id': userId,
      'created_by_device': createdByDevice,
      'title': title,
      'message': title,
      'date': date,
      'time': time,
      'timezone': timezone,
      'recurrence': recurrence,
      'status': status,
      'created_at': createdAt,
      'updated_at': updatedAt,
      'next_trigger_at': nextTriggerAt,
    };
  }
}
