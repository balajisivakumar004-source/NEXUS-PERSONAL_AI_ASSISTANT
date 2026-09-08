import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:intl/intl.dart';
import '../models/schedule.dart';
import '../services/api_service.dart';
import '../services/notification_service.dart';
import '../widgets/wave_background.dart';
import 'home_screen.dart';

class ScheduleScreen extends StatefulWidget {
  const ScheduleScreen({Key? key}) : super(key: key);

  @override
  State<ScheduleScreen> createState() => _ScheduleScreenState();
}

class _ScheduleScreenState extends State<ScheduleScreen> {
  final _apiService = ApiService();
  final _inputController = TextEditingController();

  List<Schedule> _schedules = [];
  bool _isLoading = false;
  bool _isCreating = false;

  DateTime _selectedDate = DateTime.now();
  TimeOfDay _selectedTime = TimeOfDay.fromDateTime(DateTime.now().add(const Duration(hours: 1)));

  @override
  void initState() {
    super.initState();
    _fetchSchedules();
  }

  @override
  void dispose() {
    _inputController.dispose();
    super.dispose();
  }

  Future<void> _fetchSchedules() async {
    setState(() {
      _isLoading = true;
    });

    try {
      final list = await _apiService.fetchSchedules();
      setState(() {
        _schedules = list.where((s) => s.status != 'cancelled').toList();
        _schedules.sort((a, b) => a.nextTriggerAt.compareTo(b.nextTriggerAt));
      });
    } catch (e) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed to load schedules: ${e.toString()}')),
      );
    } finally {
      setState(() {
        _isLoading = false;
      });
    }
  }

  Future<void> _pickDate() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: _selectedDate,
      firstDate: DateTime.now(),
      lastDate: DateTime.now().add(const Duration(days: 365)),
      builder: (context, child) {
        return Theme(
          data: ThemeData.dark().copyWith(
            colorScheme: const ColorScheme.dark(
              primary: Color(0xFF00F5C4),
              onPrimary: Color(0xFF070914),
              surface: Color(0xFF161824),
              onSurface: Colors.white,
            ),
          ),
          child: child!,
        );
      },
    );
    if (picked != null) {
      setState(() {
        _selectedDate = picked;
      });
    }
  }

  Future<void> _pickTime() async {
    final picked = await showTimePicker(
      context: context,
      initialTime: _selectedTime,
      builder: (context, child) {
        return Theme(
          data: ThemeData.dark().copyWith(
            colorScheme: const ColorScheme.dark(
              primary: Color(0xFF00F5C4),
              onPrimary: Color(0xFF070914),
              surface: Color(0xFF161824),
              onSurface: Colors.white,
            ),
          ),
          child: child!,
        );
      },
    );
    if (picked != null) {
      setState(() {
        _selectedTime = picked;
      });
    }
  }

  Future<void> _handleCreateSchedule() async {
    final text = _inputController.text.trim();
    if (text.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Please enter a schedule or reminder title.')),
      );
      return;
    }

    setState(() {
      _isCreating = true;
    });

    try {
      final scheduledDateTime = DateTime(
        _selectedDate.year,
        _selectedDate.month,
        _selectedDate.day,
        _selectedTime.hour,
        _selectedTime.minute,
      );

      final formattedDateStr = DateFormat('yyyy-MM-dd HH:mm').format(scheduledDateTime);
      final fullCommand = '$text at $formattedDateStr';

      final res = await _apiService.createSchedule(fullCommand);
      final notifId = DateTime.now().millisecondsSinceEpoch ~/ 1000;

      // Schedule local phone notification at designated Date & Time!
      await NotificationService().scheduleNotificationAt(
        id: notifId,
        title: text,
        body: 'Scheduled for ${DateFormat('MMM d, y - hh:mm a').format(scheduledDateTime)}',
        scheduledDate: scheduledDateTime,
      );

      _inputController.clear();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('🔔 Notification & Schedule set for ${DateFormat('MMM d, y - hh:mm a').format(scheduledDateTime)}'),
          backgroundColor: const Color(0xFF00F5C4),
        ),
      );

      _fetchSchedules();
    } catch (e) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed to create schedule: ${e.toString()}')),
      );
    } finally {
      setState(() {
        _isCreating = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final formattedDate = DateFormat('MMM d, y').format(_selectedDate);
    final formattedTime = _selectedTime.format(context);

    return Scaffold(
      backgroundColor: Colors.transparent,
      body: WaveBackgroundWrapper(
        activeIndex: 0,
        child: SafeArea(
          child: Column(
            children: [
              // Top Bar with Back Button
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 20.0, vertical: 16.0),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Row(
                      children: [
                        Container(
                          width: 40,
                          height: 40,
                          decoration: BoxDecoration(
                            color: const Color(0xFF161824).withOpacity(0.65),
                            shape: BoxShape.circle,
                            border: Border.all(color: Colors.white.withOpacity(0.12)),
                          ),
                          child: IconButton(
                            icon: const Icon(Icons.arrow_back, color: Colors.white, size: 20),
                            onPressed: () {
                              if (Navigator.canPop(context)) {
                                Navigator.pop(context);
                              } else {
                                Navigator.pushReplacement(
                                  context,
                                  MaterialPageRoute(builder: (c) => const HomeScreen()),
                                );
                              }
                            },
                          ),
                        ),
                        const SizedBox(width: 14),
                        Text(
                          'Upcoming Schedule',
                          style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 19, fontWeight: FontWeight.w700),
                        ),
                      ],
                    ),
                    Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: const Color(0xFF161824).withOpacity(0.65),
                        shape: BoxShape.circle,
                        border: Border.all(color: Colors.white.withOpacity(0.12)),
                      ),
                      child: IconButton(
                        icon: const Icon(Icons.refresh, color: Colors.white, size: 20),
                        onPressed: _fetchSchedules,
                      ),
                    ),
                  ],
                ),
              ),

              // Schedules List
              Expanded(
                child: _isLoading
                    ? const Center(child: CircularProgressIndicator(color: Color(0xFF00FFD2)))
                    : _schedules.isEmpty
                        ? Center(
                            child: Text(
                              'No upcoming schedules.',
                              style: GoogleFonts.plusJakartaSans(color: Colors.white54, fontStyle: FontStyle.italic),
                            ),
                          )
                        : ListView.builder(
                            padding: const EdgeInsets.symmetric(horizontal: 20),
                            itemCount: _schedules.length,
                            itemBuilder: (c, i) => _buildScheduleCard(_schedules[i]),
                          ),
              ),

              // Bottom Create Schedule Input Bar with Date & Time Selector Chips
              Container(
                margin: const EdgeInsets.fromLTRB(16, 8, 16, 16),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: const Color(0xFF141624).withOpacity(0.9),
                  borderRadius: BorderRadius.circular(24),
                  border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.4)),
                ),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    // Date & Time Picker Chips
                    Row(
                      children: [
                        Expanded(
                          child: InkWell(
                            onTap: _pickDate,
                            borderRadius: BorderRadius.circular(16),
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                              decoration: BoxDecoration(
                                color: const Color(0xFF00F5C4).withOpacity(0.12),
                                borderRadius: BorderRadius.circular(16),
                                border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.3)),
                              ),
                              child: Row(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  const Icon(Icons.calendar_month, color: Color(0xFF00F5C4), size: 16),
                                  const SizedBox(width: 6),
                                  Text(
                                    formattedDate,
                                    style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00F5C4), fontSize: 12, fontWeight: FontWeight.w600),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: InkWell(
                            onTap: _pickTime,
                            borderRadius: BorderRadius.circular(16),
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                              decoration: BoxDecoration(
                                color: const Color(0xFF00FFD2).withOpacity(0.12),
                                borderRadius: BorderRadius.circular(16),
                                border: Border.all(color: const Color(0xFF00FFD2).withOpacity(0.3)),
                              ),
                              child: Row(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  const Icon(Icons.access_time, color: Color(0xFF00FFD2), size: 16),
                                  const SizedBox(width: 6),
                                  Text(
                                    formattedTime,
                                    style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00FFD2), fontSize: 12, fontWeight: FontWeight.w600),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    // Input TextField + Submit Button
                    Row(
                      children: [
                        Expanded(
                          child: TextField(
                            controller: _inputController,
                            style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 13),
                            decoration: InputDecoration(
                              hintText: 'Task / Reminder (e.g. Call Mom, Physics Class)',
                              hintStyle: GoogleFonts.plusJakartaSans(color: Colors.white38, fontSize: 12),
                              border: InputBorder.none,
                              contentPadding: const EdgeInsets.symmetric(horizontal: 10),
                            ),
                            onSubmitted: (_) => _handleCreateSchedule(),
                          ),
                        ),
                        GestureDetector(
                          onTap: _isCreating ? null : _handleCreateSchedule,
                          child: Container(
                            padding: const EdgeInsets.all(10),
                            decoration: const BoxDecoration(
                              shape: BoxShape.circle,
                              color: Color(0xFF00F5C4),
                            ),
                            child: _isCreating
                                ? const SizedBox(
                                    width: 16,
                                    height: 16,
                                    child: CircularProgressIndicator(strokeWidth: 2, color: Color(0xFF070914)),
                                  )
                                : const Icon(Icons.notifications_active_rounded, color: Color(0xFF070914), size: 18),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _handleDeleteSchedule(Schedule item) async {
    final confirm = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        backgroundColor: const Color(0xFF1B182E),
        title: const Text('Delete Schedule?', style: TextStyle(color: Colors.white)),
        content: Text(
          'Are you sure you want to delete "${item.title}"?',
          style: const TextStyle(color: Colors.grey),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(c).pop(false),
            child: const Text('Cancel', style: TextStyle(color: Colors.grey)),
          ),
          TextButton(
            onPressed: () => Navigator.of(c).pop(true),
            child: const Text('Delete', style: TextStyle(color: Color(0xFFEF4444))),
          ),
        ],
      ),
    );

    if (confirm != true) return;

    try {
      final notifId = item.scheduleId.hashCode;
      await NotificationService().cancelNotification(notifId);
      await _apiService.deleteSchedule(item.scheduleId);

      setState(() {
        _schedules.removeWhere((s) => s.scheduleId == item.scheduleId);
      });

      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('🗑️ Schedule deleted successfully.'),
          backgroundColor: Color(0xFFEF4444),
          duration: Duration(seconds: 2),
        ),
      );
    } catch (e) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed to delete schedule: ${e.toString()}')),
      );
    }
  }

  Widget _buildScheduleCard(Schedule item) {
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF141624).withOpacity(0.6),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withOpacity(0.08)),
      ),
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: const Color(0xFF00F5C4).withOpacity(0.15),
              shape: BoxShape.circle,
            ),
            child: const Icon(Icons.notifications_active_outlined, color: Color(0xFF00F5C4), size: 20),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.title,
                  style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 4),
                Text(
                  'Scheduled: ${item.nextTriggerAt}',
                  style: GoogleFonts.plusJakartaSans(color: Colors.white54, fontSize: 11),
                ),
              ],
            ),
          ),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
            decoration: BoxDecoration(
              color: item.status == 'completed'
                  ? const Color(0xFF10B981).withOpacity(0.2)
                  : const Color(0xFF00FFD2).withOpacity(0.15),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(
                color: item.status == 'completed'
                    ? const Color(0xFF10B981).withOpacity(0.5)
                    : const Color(0xFF00FFD2).withOpacity(0.4),
              ),
            ),
            child: Text(
              item.status.toUpperCase(),
              style: GoogleFonts.plusJakartaSans(
                color: item.status == 'completed' ? const Color(0xFF10B981) : const Color(0xFF00FFD2),
                fontSize: 10,
                fontWeight: FontWeight.bold,
              ),
            ),
          ),
          const SizedBox(width: 6),
          IconButton(
            icon: const Icon(Icons.delete_outline_rounded, color: Color(0xFFEF4444), size: 20),
            tooltip: 'Delete Schedule',
            onPressed: () => _handleDeleteSchedule(item),
          ),
        ],
      ),
    );
  }
}
