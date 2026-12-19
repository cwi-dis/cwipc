#include "OrbbecCamera.hpp"
#include "OrbbecConfig.hpp"

OrbbecCamera::OrbbecCamera(std::shared_ptr<ob::Device> camera, OrbbecCaptureConfig& config, OrbbecCaptureMetadataConfig& metadata, int cameraIndex)
: OrbbecBaseCamera("cwipc_orbbec: OrbbecCamera", camera, config, metadata, cameraIndex)
{
    if (config.record_to_directory != "") {
        record_to_file = config.record_to_directory + "/" + camera_config.serial + ".bag";
    }
}

bool OrbbecCamera::start_camera() {
    assert(camera_stopped);
    assert(!camera_started);
    assert(camera_processing_thread == nullptr);
    if (debug) _log_debug("Starting pipeline");
    auto config = std::make_shared<ob::Config>();
    if (!_init_pipeline_for_this_camera(config)) {
        return false;
    }
    try {
        camera_pipeline->start(config);
    } catch(ob::Error& e) {
        _log_error(std::string("pipeline.start error: ") + e.what());
      return false;
    }

    _post_start_this_camera();
    // xxxjack _computePointSize()??
    camera_started = true;
    return true;
}

void OrbbecCamera::_post_start_this_camera() {
    // XXX Implement me
}


bool OrbbecCamera::_init_hardware_for_this_camera() {
    // Every property call can throw ob::Error: for example, a camera that was only just powered on
    // rejected OB_PROP_COLOR_AUTO_EXPOSURE_BOOL with "device response with error, errorCode: 3".
    // Switching to automatic mode is best effort (it is normally the default), so a failure is a warning.
    // A value that is explicitly set in the configuration but can't be applied is an error: the capturer
    // doesn't start.
    bool ok = true;
    auto set_int = [&](OBPropertyID property, int value, const char* name) {
        try {
            camera_device->setIntProperty(property, value);
        } catch (ob::Error& e) {
            _log_error(std::string("Cannot set ") + name + "=" + std::to_string(value) + ": " + e.what());
            ok = false;
        }
    };
    auto set_auto = [&](OBPropertyID property, const char* name) {
        try {
            camera_device->setBoolProperty(property, true);
        } catch (ob::Error& e) {
            _log_warning(std::string("Cannot enable ") + name + ": " + e.what());
        }
    };
    // A manual value is ignored while the camera is in the corresponding auto mode, so switch that
    // off first. Failing to do so is an error: the manual value would silently not be used.
    auto set_manual = [&](OBPropertyID auto_property, const char* auto_name, OBPropertyID property, int value, const char* name) {
        try {
            camera_device->setBoolProperty(auto_property, false);
        } catch (ob::Error& e) {
            _log_error(std::string("Cannot disable ") + auto_name + " for " + name + "=" + std::to_string(value) + ": " + e.what());
            ok = false;
            return;
        }
        set_int(property, value, name);
    };

    if (hardware.color_exposure_time >= 0) {
        set_manual(OB_PROP_COLOR_AUTO_EXPOSURE_BOOL, "color auto exposure", OB_PROP_COLOR_EXPOSURE_INT, hardware.color_exposure_time, "color_exposure_time");
    } else {
        set_auto(OB_PROP_COLOR_AUTO_EXPOSURE_BOOL, "color auto exposure");
    }

    if (hardware.color_whitebalance >= 0) {
        set_manual(OB_PROP_COLOR_AUTO_WHITE_BALANCE_BOOL, "color auto white balance", OB_PROP_COLOR_WHITE_BALANCE_INT, hardware.color_whitebalance, "color_whitebalance");
    } else {
        set_auto(OB_PROP_COLOR_AUTO_WHITE_BALANCE_BOOL, "color auto white balance");
    }

    if (hardware.color_backlight_compensation >= 0) {
        bool supported = false;
        try {
            supported = camera_device->isPropertySupported(OB_PROP_COLOR_BACKLIGHT_COMPENSATION_INT, OB_PERMISSION_WRITE);
        } catch (ob::Error& e) {
            _log_warning(std::string("Cannot query color_backlight_compensation support: ") + e.what());
        }
        if (supported) {
            set_int(OB_PROP_COLOR_BACKLIGHT_COMPENSATION_INT, hardware.color_backlight_compensation, "color_backlight_compensation");
        }
    }

    if (hardware.color_brightness >= 0) {
        set_int(OB_PROP_COLOR_BRIGHTNESS_INT, hardware.color_brightness, "color_brightness");
    }

    if (hardware.color_contrast >= 0) {
        set_int(OB_PROP_COLOR_CONTRAST_INT, hardware.color_contrast, "color_contrast");
    }

    if (hardware.color_saturation >= 0) {
        set_int(OB_PROP_COLOR_SATURATION_INT, hardware.color_saturation, "color_saturation");
    }

    if (hardware.color_sharpness >= 0) {
        set_int(OB_PROP_COLOR_SHARPNESS_INT, hardware.color_sharpness, "color_sharpness");
    }

    if (hardware.color_gain >= 0) {
        set_int(OB_PROP_COLOR_GAIN_INT, hardware.color_gain, "color_gain");
    }

    if (hardware.color_powerline_frequency >= 0) {
        set_int(OB_PROP_COLOR_POWER_LINE_FREQUENCY_INT, hardware.color_powerline_frequency, "color_powerline_frequency");
    }
    return ok;
}

bool OrbbecCamera::_init_pipeline_for_this_camera(std::shared_ptr<ob::Config> config) {
    if (camera_device == nullptr) {
        _log_error("camera_device == nullptr");
        return false;
    }
    // Create the pipeline
    camera_pipeline = nullptr;
    camera_pipeline = std::make_shared<ob::Pipeline>(camera_device);
    // Ensure device clock is synchronized with host clock.
    camera_device->timerSyncWithHost();
    // Ensure frames are synchronized
    camera_pipeline->enableFrameSync();
    // Set a flag if we want to record.
    uses_recorder = record_to_file != "";
    try {
        config->enableVideoStream(OB_STREAM_COLOR, hardware.color_width, hardware.color_height, hardware.fps, OB_FORMAT_BGRA);
        config->enableVideoStream(OB_STREAM_DEPTH, hardware.depth_width, hardware.depth_height, hardware.fps, OB_FORMAT_Y16);
        config->setFrameAggregateOutputMode(OB_FRAME_AGGREGATE_OUTPUT_ALL_TYPE_FRAME_REQUIRE);
        // xxxjack this is really only for depth2color mode.
        config->setAlignMode(ALIGN_D2C_HW_MODE);
    } catch(ob::Error& e) {
        _log_error(std::string("enableVideoStream error: ") + e.what());
        return false;
    }
    return _start_recorder();
}

bool OrbbecCamera::_start_recorder() {
    if (!uses_recorder) return true;
    _log_trace("enabling recorder to " + record_to_file);
    recording_device = std::make_shared<ob::RecordDevice>(camera_device, record_to_file);
    if (recording_device == nullptr) {
        _log_error("Recorder failed for file: " + record_to_file);
        uses_recorder = false;
        return false;
    }
    return true;
}

void OrbbecCamera::_stop_recorder() {
    recording_device = nullptr;
}

void OrbbecCamera::start_camera_streaming() {
    assert(camera_stopped);
    camera_stopped = false;
    _start_capture_thread();
    _start_processing_thread();
}

void OrbbecCamera::_start_capture_thread() {
}

void OrbbecCamera::_capture_thread_main() {
}
