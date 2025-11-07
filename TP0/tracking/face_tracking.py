######################################################################################
# This python script implements a 3D face tracking which uses a webcam               #
# to achieve face detection. This face detection is done with MediaPipe:             #
#                                                                                    #
# The script then streams the 3D position through OSC                                #
#                                                                                    #
# date: December 2019                                                                #
# authors: Cedric Fleury                                                             #
# affiliation: IMT Atlantique, Lab-STICC (Brest)                                     #
#                                                                                    #
# usage: python tracking.py x                                                        #
# where x is an optional value to tune the interpupillary distance of the            #
# tracked subject (by default, the interpupillary distance is set at 6cm).           #
######################################################################################

# import necessary modules
import sys
import time
import math
import threading 
import numpy as np
from typing import Tuple, Union

# import oscpy for OSC streaming (https://pypi.org/project/ocspy/)
from oscpy.client import OSCClient

# import opencv for image processing
import cv2

# import mediapipe for face detection
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision


########## Part 3: compute the focal length of the webcam ###########

# define the camera focal length in pixels
# Use the calbirate.py script to determine it!
fl = 468


################## Part 4: compute the 3D position ##################

# define the height of your screen in cm
screen_heigth = 20

# define the default interpupillary distance
user_ipd = 7

# Set interpupillary distance from the command parameter
if len(sys.argv) >= 2:
	user_ipd = float(sys.argv[1])

print("Tracking initialized with an interpupillary distance of " + str(user_ipd) + " cm")




# define address and port for streaming
address = "127.0.0.1"
port = 7000

clientOSC = OSCClient(address, port)
print("OSC connection established to " + address + " on port " + str(port) + "!")




# capture frames from a camera and the time 
cap = cv2.VideoCapture(0)
first_time = time.time()*1000.0

# get image size
frame_width  = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
frame_height = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
print("Video size: " + str(frame_width) + " x " + str(frame_height))


################# Part 1: understand how the face dectector works #################

# Create a new class for retrieving and storing the tracking results
class TrackingResults:
	tracking_results = None
	def get_result(self, result: vision.FaceDetectorResult, output_image: mp.Image, timestamp_ms: int):
			self.tracking_results = result
    
res = TrackingResults()

# Create a face detector instance with the live stream mode:
base_options = python.BaseOptions(model_asset_path='blaze_face_short_range.tflite')
options = vision.FaceDetectorOptions(
	base_options=base_options,
	running_mode=vision.RunningMode.LIVE_STREAM,
	result_callback=res.get_result)
detector = vision.FaceDetector.create_from_options(options)


#### visualization fonctions ####

MARGIN = 10  # pixels
ROW_SIZE = 10  # pixels
FONT_SIZE = 1
FONT_THICKNESS = 2
TEXT_COLOR = (255, 0, 0)  # red

def _normalized_to_pixel_coordinates(
    normalized_x: float, normalized_y: float, image_width: int,
    image_height: int) -> Union[None, Tuple[int, int]]:
  """Converts normalized value pair to pixel coordinates."""

  # Checks if the float value is between 0 and 1.
  def is_valid_normalized_value(value: float) -> bool:
    return (value > 0 or math.isclose(0, value)) and (value < 1 or
                                                      math.isclose(1, value))

  if not (is_valid_normalized_value(normalized_x) and
          is_valid_normalized_value(normalized_y)):
    # TODO: Draw coordinates even if it's outside of the image bounds.
    return None
  x_px = min(math.floor(normalized_x * image_width), image_width - 1)
  y_px = min(math.floor(normalized_y * image_height), image_height - 1)
  return x_px, y_px

def visualize(
    image,
    detection_result
) -> np.ndarray:
  """Draws bounding boxes and keypoints on the input image and return it.
  Args:
    image: The input RGB image.
    detection_result: The list of all "Detection" entities to be visualize.
  Returns:
    Image with bounding boxes.
  """
  annotated_image = image.copy()
  height, width, _ = image.shape


  for detection in detection_result.detections:
    # Draw bounding_box
    bbox = detection.bounding_box
    start_point = bbox.origin_x, bbox.origin_y
    end_point = bbox.origin_x + bbox.width, bbox.origin_y + bbox.height
    cv2.rectangle(annotated_image, start_point, end_point, TEXT_COLOR, 3)

    # Draw keypoints
    for keypoint in detection.keypoints:
      keypoint_px = _normalized_to_pixel_coordinates(keypoint.x, keypoint.y,
                                                     width, height)
      color, thickness, radius = (0, 255, 0), 2, 2
      cv2.circle(annotated_image, keypoint_px, thickness, color, radius)
    # TODO: comment the previous section

    #### Part 2: get the position of the eyes and compute the center of the eyes ####
    # Draw only the keypoints corresponding to the eyes
    # TODO......

    # Draw the center of the eyes with a different color
    # TODO......

    # Draw label and score
    category = detection.categories[0]
    category_name = category.category_name
    category_name = '' if category_name is None else category_name
    probability = round(category.score, 2)
    result_text = category_name + ' (' + str(probability) + ')'
    text_location = (MARGIN + bbox.origin_x,
                     MARGIN + ROW_SIZE + bbox.origin_y)
    cv2.putText(annotated_image, result_text, text_location, cv2.FONT_HERSHEY_PLAIN,
                FONT_SIZE, TEXT_COLOR, FONT_THICKNESS)

  return annotated_image

#####################################################################################

######################### Part 4: compute the 3D position ###########################

# convert the 2 position in pixels in the image to 
# a 3D position in cm in the camera reference frame
def compute3DPos(ibe_x, ibe_y, rec_ipd):
    """Compute 3D position (x, y, z) of the head w.r.t. the screen centre.

    Args:
        ibe_x (float): x-coordinate in pixels of the inter-eye midpoint.
        ibe_y (float): y-coordinate in pixels of the inter-eye midpoint.
        rec_ipd (float): interpupillary distance measured on the image (pixels).

    Returns:
        tuple[float, float, float]: (x, y, z) in centimetres where:
            • z is the distance camera–head along the optical axis (positive in
              front of the screen),
            • x is horizontal (positive to the right of the screen),
            • y is vertical (positive upwards). The origin is the screen
              centre, not the camera sensor.
    """
    # ---------- 1. Depth (z) computation -------------------------------------
    # Prevent division by zero if detection failed
    if rec_ipd is None or rec_ipd == 0:
        return (0.0, 0.0, 0.0)

    # "fl"   : focal length of the webcam (in pixels) – calibrated beforehand
    # "user_ipd" : real interpupillary distance of the user (in cm)
    # Geometry (similar triangles):  z = (IPD_real * focal) / IPD_image
    global fl, user_ipd
    z = (user_ipd * fl) / rec_ipd  # cm

    # ---------- 2. Lateral coordinates (x, y) computation --------------------
    # Retrieve optical centre in pixels
    global frame_width, frame_height
    cx = frame_width / 2.0
    cy = frame_height / 2.0

    # Convert pixel displacement to centimetres in camera reference frame
    # X axis: right is positive; Y axis: up is positive (Yup)
    x_cam = (ibe_x - cx) * z / fl
    y_cam = -(ibe_y - cy) * z / fl  # minus sign because pixel y grows downwards

    # ---------- 3. Shift origin to the screen centre -------------------------
    global screen_heigth
    # Camera is assumed to be centred horizontally and located at the top edge
    # of the screen; the screen centre is therefore half the screen height
    # below the camera.
    y = y_cam - (screen_heigth / 2.0)
    x = x_cam

    # Optional: print the depth once for sanity check (can be commented-out)
    # print(f"Estimated depth z: {z:.2f} cm")

    return (x, y, z)





################################ main fonction ##############################
	
def runtracking():

	print("\nTracking started !!!")
	print("Hit ESC key to quit...")
	
	# infinite loop for processing the video stream
	while True:

		# add to delay to avoid that the loop run too fast
		time.sleep(0.05)

		# read one frame from a camera and get the frame timestamp
		ret, img_bgr = cap.read()
		frame_timestamp_ms = int(time.time()*1000 - first_time)

		# Convert the opencv image to RGB
		img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)

		# Convert the frame received from OpenCV to a MediaPipe’s Image object.
		mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=img_rgb) 

		# Send live image data to perform face detection.
		# The results are accessible via the `result_callback` provided in
		# the `FaceDetectorOptions` object.
		# The face detector must be created with the live stream mode.
		detector.detect_async(mp_image, frame_timestamp_ms)

		if res.tracking_results != None:
			#### Part 2: get the position of the eyes and compute the center of the eyes ####

			# If faces detected, choose the largest one (closest to camera)
			if len(res.tracking_results.detections) > 0:
				# Select biggest bounding box
				biggest = max(res.tracking_results.detections,
								key=lambda d: d.bounding_box.width * d.bounding_box.height)

				# BlazeFace returns 6 keypoints in order: right eye, left eye, nose,
				# mouth_right, mouth_left, right_ear, left_ear in SHORT_RANGE
				# Here we take the first two (eyes). They are normalized coordinates.
				left_eye_kp  = biggest.keypoints[1]
				right_eye_kp = biggest.keypoints[0]

				# Convert normalized to pixel coordinates
				le_px = _normalized_to_pixel_coordinates(left_eye_kp.x,  left_eye_kp.y,
																int(frame_width), int(frame_height))
				re_px = _normalized_to_pixel_coordinates(right_eye_kp.x, right_eye_kp.y,
																int(frame_width), int(frame_height))

				if le_px and re_px:
					(lx, ly), (rx, ry) = le_px, re_px

					# Center between eyes
					ibe_x = (lx + rx) / 2.0
					ibe_y = (ly + ry) / 2.0

					# interpupillary distance in pixels
					ipd_px = math.hypot(lx - rx, ly - ry)

					# ---------------- Part 4: 3-D position ----------------
					pos_x, pos_y, pos_z = compute3DPos(ibe_x, ibe_y, ipd_px)

					# Roll (tilt) angle in degrees
					roll_rad = math.atan2((ly - ry), (rx - lx))
					roll_deg = math.degrees(roll_rad)
					print(f"3D position: x={pos_x:.2f} cm, z={pos_z:.2f} cm, roll={roll_deg:.1f}°")

					# ---------------- Part 5: OSC send -------------------
					clientOSC.send_message(b'/tracker/head/pos_xyzr', [pos_x, pos_y, pos_z, roll_deg])
  
			# Display an image in a window (you can avoid to display the image to improve the performance)
			annotated_image = mp_image.numpy_view()
			annotated_image = visualize(annotated_image, res.tracking_results)
			bgr_annotated_image = cv2.cvtColor(annotated_image, cv2.COLOR_RGB2BGR)
			cv2.imshow('img', bgr_annotated_image)
  
		# Wait for Esc key to stop 
		k = cv2.waitKey(30) & 0xff
		if k == 27: 
	   		break
  
	# release the video stream from the camera
	cap.release()
	  
	# close the associated window 
	cv2.destroyAllWindows() 


############################ program execution #############################
			
runtracking()